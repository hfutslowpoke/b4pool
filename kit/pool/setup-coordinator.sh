#!/usr/bin/env bash
set -euo pipefail
umask 077

kit="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
template="${1:-$kit/pool/pool.example.json}"
pool_dir="${B4POOL_DIR:-$HOME/.config/b4pool/default}"
python="${B4POOL_PYTHON:-python3}"
"$python" -c 'import sys; sys.exit("Python 3.10 or newer is required" if sys.version_info < (3, 10) else 0)'
mkdir -p "$pool_dir"/{accounts,notebooks,state}
chmod 700 "$pool_dir" "$pool_dir"/{accounts,notebooks,state}
pool_dir="$(cd -- "$pool_dir" && pwd)"

if [[ -z "${B4POOL_PYTHON:-}" ]]; then
    if [[ ! -x "$pool_dir/.venv/bin/python" ]]; then
        "$python" -m venv "$pool_dir/.venv"
    fi
    python="$pool_dir/.venv/bin/python"
    if ! "$python" -c 'import requests, websocket' >/dev/null 2>&1; then
        "$python" -m pip install -r "$kit/requirements.txt"
    fi
else
    python="$(command -v "$python")"
    "$python" -c 'import requests, websocket'
fi

"$python" - "$template" "$pool_dir" <<'PY'
import json
from pathlib import Path
import re
import sys

template, root = map(Path, sys.argv[1:])
path = root / "pool.json"
if path.exists():
    print("Using existing coordinator configuration.")
    raise SystemExit(0)
config = json.loads(template.read_text())
slots = config["slots"]
if not slots:
    raise SystemExit("Provide at least one slot in the configuration template.")
descriptor_names = [Path(slot["env"]).name for slot in slots.values()]
if len(set(descriptor_names)) != len(descriptor_names):
    raise SystemExit("Use a separate descriptor filename for each slot.")
for slot in slots.values():
    account = slot["account"]
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", account) or account.startswith("replace-with-"):
        raise SystemExit("Set the actual GitCode account in each slot of the template.")
    slot["env"] = str(root / "notebooks" / Path(slot["env"]).name)
    slot["drain"] = True
config["state_dir"] = str(root / "state")
config["account_dir"] = str(root / "accounts")
with path.open("x") as output:
    json.dump(config, output, indent=2)
    output.write("\n")
PY

printf 'Start coordinator: %q %q --config %q serve\n' "$python" "$kit/pool/b4pool.py" "$pool_dir/pool.json"
printf 'Check local status: %q %q --config %q --local env1 status\n' "$python" "$kit/pool/b4pool.py" "$pool_dir/pool.json"
