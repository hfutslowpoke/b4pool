"""Read the installed CANN and the actual 910B4 board ID through Jupyter."""
import argparse
import json
import os
from pathlib import Path

from b4ctl import connect

KIT = Path(__file__).resolve().parent
SDK_SCRIPT = r'''
set -eo pipefail
for candidate in /opt/conda/Ascend/cann-9.0.0/set_env.sh /usr/local/Ascend/cann-9.2.1/set_env.sh; do
    if [[ -r "$candidate" ]]; then
        source "$candidate" >/dev/null
        printf '%s\n' "$ASCEND_HOME_PATH"
        exec python3 -
    fi
done
printf '%s\n' 'Expected SDK was not found.' >&2
exit 1
'''


def probe(source, output):
    notebook = json.loads(source.read_bytes())
    runner = connect(source)
    runner.get("/api/contents", params={"content": 0})
    serial_reader = (KIT / "read_board_serial.py").read_text()
    kernel = runner.start_kernel()
    try:
        code = (
            "import subprocess\n"
            f"probe = subprocess.run(['bash', '-c', {SDK_SCRIPT!r}], "
            f"input={serial_reader!r}, text=True, capture_output=True, timeout=35, check=True)\n"
            "print(probe.stdout, end='', flush=True)"
        )
        result = runner.execute(kernel, code, timeout=45)
    finally:
        runner.stop_kernel(kernel)
    lines = result.get("text", "").strip().splitlines()
    if result.get("status") != "ok" or len(lines) != 2:
        raise RuntimeError("SDK or physical 910B4 inspection failed")
    notebook.update(physical_device_id=lines[1].strip().casefold(), sdk_root=lines[0])
    with output.open("x") as handle:
        json.dump(notebook, handle, indent=2)
        handle.write("\n")
    print(f"REST and WSS passed. Real 910B4 identified. SDK {lines[0]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    probe(args.input, args.output)
