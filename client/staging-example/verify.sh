#!/usr/bin/env bash
set -euo pipefail
python3 - "$B4_ARTIFACTS" <<'PY'
from pathlib import Path
import sys

artifacts = Path(sys.argv[1])
data = (artifacts / 'device-output.bin').read_bytes()
if data != b'\x5a' * 4096:
    raise SystemExit('Unexpected device output')
(artifacts / 'verified.txt').write_text('PASS: 4096 bytes from device memory\n')
PY
