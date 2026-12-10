from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import tarfile
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import b4pool
import worker


class PoolTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.database = b4pool.open_database(self.root)
        self.addCleanup(self.database.close)
        self.source = self.root / "example"
        self.source.mkdir()
        (self.source / "run_npu.sh").write_text("true\n")
        self.data = b4pool.pack(self.source)

    def submit(self, job, owner="env1"):
        return b4pool.add_job(self.root, self.database, owner, job, 60, 180, self.data)

    def test_submit_retry_and_owner_scope(self):
        first = self.submit("job-ab")
        self.assertEqual(self.submit("job-ab"), first)
        self.assertEqual(b4pool.pack(self.source), self.data)
        self.submit("job-ab", "env2")
        with self.assertRaisesRegex(ValueError, "no such job"):
            b4pool.record(self.database, "env3", "job-ab")
        (self.source / "run_npu.sh").write_text("false\n")
        with self.assertRaisesRegex(ValueError, "different staging"):
            b4pool.add_job(self.root, self.database, "env1", "job-ab", 60, 180,
                           b4pool.pack(self.source))

    def test_traversal(self):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            archive.addfile(tarfile.TarInfo("../escaped"))
        with self.assertRaisesRegex(ValueError, "invalid archive"):
            b4pool.unpack(buffer.getvalue(), self.source)
        self.assertFalse((self.root / "escaped").exists())

    def test_old_generation_and_running_grant_block_new_npu(self):
        self.submit("q01-active")
        self.submit("q02-ready")
        slot = worker.Slot("a", "a", "old", "", time.time() + 3000, False)
        rows = worker.read_active(self.database)
        with self.database:
            for job in rows:
                phase = "npu" if job["job"] == "q01-active" else "ready"
                worker.change(self.database, job, phase=phase, slot=slot.name,
                              generation=slot.generation, expires=slot.expires)
            worker.grant_npu(self.database, worker.read_active(self.database),
                             {"a": slot}, time.time())
        self.assertEqual(b4pool.record(self.database, "env1", "q02-ready")["phase"], "ready")
        replacement = {**rows[0], "generation": "new"}
        original = {**rows[0], "generation": "old"}
        self.assertNotEqual(worker.remote_folder(original), worker.remote_folder(replacement))

    def test_fourteen_jobs_share_six_devices(self):
        usable_names = {f"slot{index}" for index in range(6)}
        config = {"slots": {}}
        for index, name in enumerate(sorted(usable_names), start=1):
            path = self.root / (name + ".json")
            path.write_text(json.dumps({
                "account": name, "notebook_id": name, "base_url": str(index),
                "created_at": "2025-01-01T00:00:00+00:00", "ttl_minutes": 600,
            }))
            config["slots"][name] = {"env": str(path)}
        config_path = self.root / "config.json"
        config_path.write_text(json.dumps(config))
        for index in range(1, 15):
            self.submit(f"q{index:02}-bench", f"env{index % 3 + 1}")
        started = set()
        active = set()
        completion_count = 0
        largest_concurrency = 0
        duplicate_npu = False
        network_failure = False
        clock = 1735689600 + 60  # Shortly after all fixture notebooks start.
        lock = threading.Lock()

        def fake_step(root, slot, job):
            nonlocal completion_count, largest_concurrency, duplicate_npu, network_failure
            if job["phase"] == "upload":
                return {"phase": "build"}
            if job["phase"] == "build":
                time.sleep(0.03)
                return {"phase": "ready"}
            if job["phase"] == "npu":
                with lock:
                    if slot.name in active:
                        duplicate_npu = True
                    active.add(slot.name)
                    started.add(slot.name)
                    largest_concurrency = max(largest_concurrency, len(active))
                    if not network_failure:
                        network_failure = True
                        active.remove(slot.name)
                        raise TimeoutError()
                time.sleep(0.08)
                with lock:
                    active.remove(slot.name)
                return {"phase": "collect", "outcome": "done", "npu_elapsed": 0.08}
            completion_count += 1
            return {"phase": "done"}

        def fake_sleep(seconds):
            nonlocal clock
            clock += 5
            if not worker.read_active(self.database) or clock > 1735689900:
                raise StopIteration
            time.sleep(0.01)

        with ThreadPoolExecutor(max_workers=32) as pool:
            with (patch.object(worker, "time", SimpleNamespace(time=lambda: clock, sleep=fake_sleep)),
                  patch.object(worker, "probe", lambda slot: True),
                  patch.object(worker, "remote_step", fake_step)):
                with self.assertRaises(StopIteration):
                    worker.run_loop(self.root, config_path, self.database, pool)
        self.assertFalse(duplicate_npu)
        self.assertEqual(started, usable_names)
        self.assertEqual(largest_concurrency, 6)
        self.assertEqual(completion_count, 14)
        self.assertEqual(worker.read_active(self.database), [])

    def test_invalid_slots_do_not_block_other_cards(self):
        broken = self.root / "broken.json"
        broken.write_text("not JSON")
        duplicate = self.root / "duplicate.json"
        healthy = self.root / "healthy.json"
        for file in (duplicate, healthy):
            file.write_text(json.dumps({"account": file.stem, "notebook_id": file.stem,
                                        "base_url": file.stem, "ttl_minutes": 600,
                                        "created_at": "2025-01-01T00:00:00+00:00"}))
        config = {"slots": {name: {"env": str(file)} for name, file in
                            (("A", broken), ("B", duplicate), ("C", duplicate), ("D", healthy))}}
        valid, invalid = worker.slots_from(config)
        self.assertEqual(set(valid), {"D"})
        self.assertEqual(invalid, {"A", "B", "C"})

    def test_same_account_can_use_two_verified_cards(self):
        created = "2025-01-01T00:00:00+00:00"
        slots = {}
        for index in range(6):
            for suffix, ttl, path in (("long", 600, "learning"), ("short", 120, "online-action")):
                name = f"card{index}-{suffix}"
                descriptor = self.root / (name + ".json")
                descriptor.write_text(json.dumps({
                    "account": f"account{index}",
                    "notebook_id": name,
                    "base_url": f"https://example.test/{path}/{name}",
                    "created_at": created,
                    "ttl_minutes": ttl,
                    "physical_device_id": f"physical-{name}",
                }))
                slots[name] = {"env": str(descriptor)}
        usable, invalid = worker.slots_from({"slots": slots})
        self.assertFalse(invalid)
        self.assertEqual(set(usable), set(slots))
        self.assertEqual(usable["card0-short"].expires, 1735689600 + 120 * 60)
        now = 1735689600 + 60
        for index in range(1, 13):
            self.submit(f"q{index:02}-mixed-pool")
        with self.database:
            worker.allocate(self.database, worker.read_active(self.database), usable, now)
            for job in worker.read_active(self.database):
                self.assertEqual(job["phase"], "upload")
                worker.change(self.database, job, phase="ready")
            worker.grant_npu(self.database, worker.read_active(self.database), usable, now)
        running = [job["slot"] for job in worker.read_active(self.database)
                   if job["phase"] == "npu"]
        self.assertEqual(len(running), 12)
        self.assertEqual(set(running), set(usable))

        now = usable["card0-short"].expires - worker.GUARD
        short = {"card0-short": usable["card0-short"]}
        self.assertIsNone(worker.choose_slot({"build_s": 30, "npu_s": 15}, short,
                                             {"card0-short": []}, now))

    def test_legacy_sdk_script_stays_on_long_notebook(self):
        now = time.time()
        long = worker.Slot("long", "a", "a", "https://example.test/learn/a",
                           now + 3600, False, "device-a")
        short = worker.Slot("short", "a", "b", "https://example.test/online-action/b",
                            now + 5000, False, "device-b")
        script = self.source / "run_npu.sh"
        script.write_text("source /opt/conda/Ascend/cann-9.0.0/set_env.sh\n")
        b4pool.add_job(self.root, self.database, "env1", "q11-pinned-sdk", 60, 180,
                       b4pool.pack(self.source))
        script.write_text('source "${ASCEND_HOME_PATH:-/opt/conda/Ascend/cann-9.0.0}/set_env.sh"\n')
        b4pool.add_job(self.root, self.database, "env1", "q11-env-sdk", 60, 180,
                       b4pool.pack(self.source))
        with self.database:
            worker.allocate(self.database, worker.read_active(self.database),
                            {"short": short}, now, self.root)
            self.assertEqual(b4pool.record(self.database, "env1", "q11-pinned-sdk")["phase"],
                             "queued")
            self.assertEqual(b4pool.record(self.database, "env1", "q11-env-sdk")["slot"],
                             "short")
            worker.allocate(self.database, worker.read_active(self.database),
                            {"long": long, "short": short}, now, self.root)
        self.assertEqual(b4pool.record(self.database, "env1", "q11-pinned-sdk")["slot"], "long")

    def test_missing_sibling_physical_id_only_invalidates_that_slot(self):
        self.check_physical_cards("shared", None, expect_a_valid=True)

    def test_duplicate_card_is_rejected_even_across_accounts(self):
        self.check_physical_cards("other", "  hardware-SERIAL  ", expect_a_valid=False)

    def check_physical_cards(self, second_account, second_hardware, expect_a_valid):
        slots = {}
        for name, account, hardware in (("A", "shared", "hardware-serial"),
                                        ("B", second_account, second_hardware),
                                        ("C", "unrelated", None)):
            descriptor = self.root / (name + ".json")
            descriptor.write_text(json.dumps({
                "account": account, "notebook_id": name, "base_url": name,
                "created_at": "2025-01-01T00:00:00+00:00", "ttl_minutes": 120,
                "physical_device_id": hardware,
            }))
            slots[name] = {"env": str(descriptor)}
        valid, invalid = worker.slots_from({"slots": slots})
        self.assertEqual(set(valid), {"A", "C"} if expect_a_valid else {"C"})
        self.assertEqual(invalid, {"B"} if expect_a_valid else {"A", "B"})


if __name__ == "__main__":
    unittest.main()
