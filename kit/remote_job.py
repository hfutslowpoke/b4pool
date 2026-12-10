"""Run one uploaded job stage in a GitCode notebook."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
PAYLOAD = ROOT / "payload"
STAGES = ROOT / "artifacts" / "stages"
SCRIPTS = {"build": "build.sh", "npu": "run_npu.sh", "verify": "verify.sh"}


def save_state(stage, **state):
    path = STAGES / stage / "state.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state) + "\n")
    tmp.replace(path)


def read_state(stage):
    path = STAGES / stage / "state.json"
    return json.loads(path.read_text()) if path.is_file() else {}


def start(stage):
    if not (PAYLOAD / SCRIPTS[stage]).is_file():
        raise ValueError(f"Missing {SCRIPTS[stage]}")
    for previous in list(SCRIPTS)[:list(SCRIPTS).index(stage)]:
        if (PAYLOAD / SCRIPTS[previous]).is_file() and read_state(previous).get("state") != "done":
            raise ValueError(f"Finish {previous} first")
    folder = STAGES / stage
    folder.mkdir(parents=True)
    save_state(stage, state="queued", queued_at=time.time())
    with (folder / "run.log").open("wb") as log:
        try:
            subprocess.Popen(
                [sys.executable, __file__, "worker", stage], cwd=ROOT,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError:
            save_state(stage, **{**read_state(stage), "state": "failed", "finished_at": time.time()})
            raise


def worker(stage):
    if stage != "npu":
        active(stage)
        return
    # Every job in the same notebook uses the same device lock.
    env = {**os.environ, "NPU_LOCK": "/tmp/cann-npu.lock"}
    command = ["bash", str(ROOT / "npu_lock.sh"), sys.executable, __file__, "active", stage]
    result = subprocess.run(command, env=env, check=False)
    state = read_state(stage)
    if state["state"] in ("queued", "running"):
        save_state(stage, **{**state, "state": "failed", "exit_code": result.returncode,
                             "finished_at": time.time()})


def active(stage):
    state = {**read_state(stage), "state": "running", "started_at": time.time()}
    save_state(stage, **state)
    env = {**os.environ, "B4_ARTIFACTS": str(ROOT / "artifacts")}
    exit_code = 1
    try:
        script = str(PAYLOAD / SCRIPTS[stage])
        command = ["bash", script]
        # Personal Notebooks expose bisheng on PATH before CANN's CMake
        # prefix and runtime libraries have been loaded.
        personal_sdk = Path("/usr/local/Ascend/cann-9.2.1/set_env.sh")
        if personal_sdk.is_file():
            configured = env.get("ASCEND_HOME_PATH")
            activation = Path(configured) / "set_env.sh" if configured else personal_sdk
            if not activation.is_file():
                activation = personal_sdk
            command = ["bash", "-c", 'source "$1" && exec bash "$2"',
                       "b4pool", str(activation), script]
        exit_code = subprocess.run(command, cwd=PAYLOAD, env=env, check=False).returncode
    finally:
        save_state(stage, **{**state, "state": "done" if exit_code == 0 else "failed",
                             "exit_code": exit_code, "finished_at": time.time()})


if __name__ == "__main__":
    actions = {"start": start, "worker": worker, "active": active}
    actions[sys.argv[1]](sys.argv[2])
