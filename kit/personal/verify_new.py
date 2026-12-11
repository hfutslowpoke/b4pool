"""Verify a freshly created personal Notebook and write its descriptor.

``renew_personal.sh`` sets ``B4_PERSONAL_SLOT``, ``B4_PERSONAL_STAGE`` and
``B4POOL_DIR``.  The stage must contain ``create-responses.ndjson`` from
``inspect.cjs --create``.  The script checks that the provider returned a new
execution generation with a fresh 2h/5h lease, probes the real board serial,
and refuses a board already used by another active slot.
"""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit, urlunsplit

from b4ctl import connect
from worker import slots_from


stage = Path(os.environ.get("B4_PERSONAL_STAGE", Path(__file__).resolve().parent))
pool = Path(os.environ.get("B4POOL_DIR", stage.parent)).expanduser().resolve()
slot_name = os.environ.get("B4_PERSONAL_SLOT")
if not slot_name:
    raise SystemExit("B4_PERSONAL_SLOT is required")
if not re.fullmatch(r"b4-[a-z0-9]+-online", slot_name):
    raise ValueError("Expected a personal Notebook slot.")
records = [json.loads(line) for line in (stage/"create-responses.ndjson").read_text().splitlines()]
starts = [r for r in records if r["method"] == "POST"
          and r["path"].endswith("/notebook") and isinstance(r["result"], dict)
          and "notebook_id" in r["result"]]
if len(starts) != 1:
    raise RuntimeError("Expected one accepted personal Notebook launch.")
provider = next(r["result"] for r in reversed(records)
                if r["method"] == "GET" and isinstance(r["result"], dict)
                and r["result"].get("status") == 1
                and r["result"].get("notebook_id") == starts[0]["result"]["notebook_id"]
                and r["result"].get("access_url"))
url = urlsplit(provider["access_url"])
parts = url.path.split("/")
if url.scheme != "https" or url.hostname != "aihub-run.gitcode.com" or parts[1] != "online-action":
    raise ValueError("Unexpected personal Notebook route.")
config = json.loads((pool/"pool.json").read_text())
old = config["slots"][slot_name]
previous = json.loads(Path(old["env"]).expanduser().read_text())
cst = timezone(timedelta(hours=8))


def parse_iso(value: str) -> datetime:
    """Parse ISO timestamps from both Python and the GitCode web UI.

    Python 3.10's ``fromisoformat`` does not accept a trailing ``Z``; the
    GitCode UI returns that form in its request log.
    """
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


created = parse_iso(provider["start_time"])
expires = parse_iso(provider["expire_time"])
if created.tzinfo is None:
    created = created.replace(tzinfo=cst)
else:
    created = created.astimezone(cst)
if expires.tzinfo is None:
    expires = expires.replace(tzinfo=cst)
else:
    expires = expires.astimezone(cst)
prior_created = parse_iso(previous["created_at"]).astimezone(cst)
request_at = parse_iso(starts[0]["time"]).astimezone(cst)
lease = expires-created
if lease not in (timedelta(hours=2), timedelta(hours=5)):
    raise ValueError("Provider lease differs from the known personal Notebook durations.")
if not request_at-timedelta(seconds=2) <= created <= datetime.now(cst):
    raise ValueError("The provider did not return a fresh lease.")
if expires <= datetime.now(cst)+timedelta(minutes=15):
    raise ValueError("The lease is already inside the drain window.")
generation = str(provider["start_id"])
if not generation or generation == previous["notebook_id"]:
    raise ValueError("No new execution generation.")
old_records = records
stop_log = stage/"stop-responses.ndjson"
if stop_log.exists():
    old_records = records+[json.loads(line) for line in stop_log.read_text().splitlines()]
prior_generation = [r["result"].get("start_id") for r in old_records
                    if isinstance(r["result"], dict) and r["result"].get("start_id")
                    and r["result"].get("status") in (1, 2)
                    and r["result"].get("start_time") == prior_created.strftime("%Y-%m-%dT%H:%M:%S")]
if not prior_generation or any(str(value) == generation for value in prior_generation):
    raise ValueError("The provider has not replaced the previous execution generation.")
row = dict(account=old["account"], notebook_id=generation,
           provider_notebook_id=str(provider["notebook_id"]),
           base_url=urlunsplit((url.scheme, url.netloc, "/".join(parts[:3]), "", "")),
           created_at=created.isoformat(), ttl_minutes=int(lease.total_seconds()/60))
incoming = stage/"notebooks"/(slot_name.removesuffix("-online")+"-2h.json")
incoming.parent.mkdir(mode=0o700, exist_ok=True)
incoming.write_text(json.dumps(row, indent=2)+"\n")
j = connect(incoming)
with j.s.get(j.base+"/api/contents", params={"content": 0}, timeout=12) as response:
    response.raise_for_status()
script = (stage/"read_board_serial.py").read_text()
shell = ("set -eo pipefail\nsource /usr/local/Ascend/cann-9.2.1/set_env.sh\n"
         'printf "SDK=%s\\n" "$ASCEND_HOME_PATH"\npython3 - <<\'BOARD\'\n'
         + script + "\nBOARD\n")
kernel = j.start_kernel()
try:
    code = f'import subprocess\n_serial=subprocess.run(["bash","-c",{shell!r}],check=True,timeout=26)'
    result = j.execute(kernel, code, timeout=35)
finally:
    j.stop_kernel(kernel)
lines = result["text"].strip().splitlines()
if result["status"] != "ok" or len(lines) != 2 or not lines[0].startswith("SDK="):
    raise RuntimeError("Real-board check failed.")
serial = lines[1].strip().casefold()
slots, _ = slots_from(config)
active = [name for name, slot in slots.items() if slot.expires > datetime.now().timestamp()
          and not slot.draining]
duplicate = [name for name in active if slots[name].physical_device_id == serial
             and name != slot_name]
if duplicate:
    raise RuntimeError(f"Physical board already present in {duplicate}.")
row["physical_device_id"] = serial
incoming.write_text(json.dumps(row, indent=2)+"\n")
print("910B4 confirmed and independent of", len(active), "current pool boards.")
print("Provider start", created.isoformat(), "expires", expires.isoformat(), lines[0])
