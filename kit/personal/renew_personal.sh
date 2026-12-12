#!/usr/bin/env bash
# Renew one GitCode personal ("online-action") Notebook slot.
#
# Usage:
#   B4POOL_DIR=~/.config/b4pool/default \
#     bash kit/personal/renew_personal.sh b4-example-online
#
# The slot must already exist in pool.json and point at an active descriptor.
# The script drains the slot, waits for its jobs, stops the old Notebook,
# creates a fresh one through the GitCode web UI, verifies the new lease and
# board, runs the smoke job, then registers/opens the slot.
#
# It never touches another slot and never pushes Git.
set -euo pipefail
umask 077

slot=${1:?usage: renew_personal.sh b4-ACCOUNT-online}
[[ $slot =~ ^b4-[a-z0-9]+-online$ ]] || exit 2

tools_dir="$(cd "$(dirname "$0")" && pwd)"
kit="$(cd "$tools_dir/.." && pwd)"
pool="${B4POOL_DIR:-$HOME/.config/b4pool/default}"
[[ -d "$pool" ]] || { echo "pool directory not found: $pool" >&2; exit 1; }
pool="$(cd "$pool" && pwd)"
python="$pool/.venv/bin/python"

[[ -r "$pool/pool.json" ]] || { echo "missing $pool/pool.json" >&2; exit 1; }
[[ -x "$python" ]] || { echo "missing Python venv: $python" >&2; exit 1; }
command -v node >/dev/null || { echo "node is required for the GitCode UI step" >&2; exit 1; }

stage="${B4_PERSONAL_STAGE:-$(mktemp -d "$pool/renew-${slot}.XXXXXX")}"
[[ "$(dirname "$stage")" == "$pool" ]] || {
    echo "B4_PERSONAL_STAGE must be a directory directly under $pool" >&2
    exit 1
}

export B4_PERSONAL_SLOT="$slot" B4_PERSONAL_STAGE="$stage"
export GITCODE_ACCOUNT_DIR="$pool/accounts"
if [[ -n "${B4_GITCODE_PROXY:-}" ]]; then
    # Route both Playwright and Python (requests/urllib3) through the same
    # local reverse proxy.  Needed on hosts where WSL cannot reach GitCode
    # directly.
    export GITCODE_NO_PROXY=0
    export HTTPS_PROXY="$B4_GITCODE_PROXY" HTTP_PROXY="$B4_GITCODE_PROXY"
    export B4_CHROMIUM_PROXY="${B4_CHROMIUM_PROXY:-$B4_GITCODE_PROXY}"
    unset NO_PROXY no_proxy
else
    export GITCODE_NO_PROXY=1
    export NO_PROXY="${NO_PROXY:+$NO_PROXY,}aihub-run.gitcode.com,gitcode.com"
    export no_proxy="${no_proxy:+$no_proxy,}aihub-run.gitcode.com,gitcode.com"
fi
export PYTHONPATH="$kit/pool:$kit"
export B4POOL_DIR="$pool"
export B4_PLAYWRIGHT_MODULE="${B4_PLAYWRIGHT_MODULE:-playwright}"

# Resolve node_modules from kit/personal even when the caller's cwd is the
# repository root (renew_due.py is commonly invoked there).
cd "$tools_dir"

# Fail before touching the pool if Playwright cannot launch Chromium.
node -e 'require(process.env.B4_PLAYWRIGHT_MODULE).chromium.launch({timeout:10000,args:["--no-proxy-server"]}).then(browser=>browser.close()).catch(error=>{console.error(error.message.split("\n")[0]);process.exitCode=1;});'

exec 9>"$pool/personal-renew-$slot.lock"
flock -n 9 || { echo "another renewal is already running for $slot" >&2; exit 1; }

printf 'Renewal evidence directory %s\n' "$stage"
cp "$kit/read_board_serial.py" "$stage/read_board_serial.py"
cp "$tools_dir/register_online.py" "$stage/register_online.py"

# 1. Mark the slot draining, atomically.  Refuse if pool.json changed.
"$python" - "$pool" "$stage" "$slot" <<'PY'
from pathlib import Path
import json, sys, tempfile, time
pool, stage = map(Path, sys.argv[1:3])
slot = sys.argv[3]
path = pool / "pool.json"
before = path.read_bytes()
config = json.loads(before)
row = config["slots"][slot]
if not row.get("drain"):
    row["drain"] = True
    with tempfile.NamedTemporaryFile(dir=pool, prefix="pool.drain-", delete=False) as handle:
        temporary = Path(handle.name)
        handle.write((json.dumps(config, indent=2) + "\n").encode())
    try:
        if path.read_bytes() != before:
            raise RuntimeError("Pool changed during the drain update.")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
(stage / "prior.json").write_text(row["env"] + "\n")
(stage / "drain-at").write_text(str(time.time()) + "\n")
print(slot, "draining")
PY

# 2. Wait until the coordinator reports draining/expired/offline and the slot
#    owns no active jobs.  Never force-stop a running NPU job.
"$python" - "$slot" "$stage/drain-at" <<'PY'
from pathlib import Path
import json, sqlite3, sys, time
pool = Path(sys.argv[2]).parent.parent
state = Path(json.loads((pool / "pool.json").read_text())["state_dir"]).expanduser()
snapshot = state / "slots-status.json"
database = sqlite3.connect(f"file:{state}/jobs.sqlite?mode=ro", uri=True)
changed = float(Path(sys.argv[2]).read_text())
deadline = time.monotonic() + 600
while True:
    jobs = database.execute(
        "SELECT phase,count(*) FROM jobs WHERE slot=? "
        "AND phase NOT IN ('done','failed','lost') GROUP BY phase",
        (sys.argv[1],),
    ).fetchall()
    report = json.loads(snapshot.read_text())
    status = next(s["state"] for s in report["slots"] if s["slot"] == sys.argv[1])
    if report["at"] >= changed and status in ("draining", "expired", "offline") and not jobs:
        break
    if time.monotonic() >= deadline:
        raise SystemExit(f"Still draining: {jobs}")
    time.sleep(5)
PY

# 3. Stop the old lease, create a new one once, verify the fresh lease.
node "$tools_dir/inspect.cjs" --stop
node "$tools_dir/inspect.cjs" --create
"$python" "$tools_dir/verify_new.py"

# 4. Smoke the new Notebook through the same upload/build/npu/verify path.
smoke="$stage/renewal-smoke"
mkdir "$smoke"
cp "$kit"/smoke/* "$smoke/"
descriptor="$stage/notebooks/${slot%-online}-2h.json"
job="b4-${slot#b4-}-renewal-$(date +%Y%m%d-%H%M)"
"$python" "$kit/b4ctl.py" --env "$descriptor" upload "$job" "$smoke"
"$python" "$kit/b4ctl.py" --env "$descriptor" run "$job" build --timeout 120
"$python" "$kit/b4ctl.py" --env "$descriptor" run "$job" npu --timeout 75
"$python" "$kit/b4ctl.py" --env "$descriptor" run "$job" verify --timeout 60
"$python" "$kit/b4ctl.py" --env "$descriptor" collect "$job" "$stage/renewal-smoke-results"
cat "$stage/renewal-smoke-results/verified.txt"

# 5. Register and open only this slot.
"$python" "$stage/register_online.py" --kit "$kit" --config "$pool/pool.json" --open "$slot" --apply
