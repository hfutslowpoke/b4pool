"""Read the board ID of the single visible 910B4 after sourcing CANN."""
import re
import subprocess
import sys


def npu_smi(*args):
    return subprocess.check_output(["npu-smi", *args], text=True, timeout=15)


def board_serial():
    indexes = set(re.findall(r"^\|\s*(\d+)\s+910B4\s*\|", npu_smi("info"), re.M))
    if len(indexes) != 1:
        raise ValueError("expected exactly one visible 910B4")
    index, = indexes
    info = npu_smi("info", "-t", "board", "-i", index)
    serial = re.search(r"^\s*(?:Serial Number|Serial No\.?|Board SN)\s*:\s*(\S+)",
                       info, re.I | re.M)
    if not serial:
        raise ValueError("board serial not available")
    value = serial[1].casefold()
    if not value.strip("0-") or value in {"n/a", "na", "unknown", "none", "--"}:
        raise ValueError("board serial not available")
    return value


if __name__ == "__main__":
    try:
        print(board_serial())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
