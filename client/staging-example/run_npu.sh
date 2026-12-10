#!/usr/bin/env bash
set -eo pipefail
source ./activate-cann.sh
timeout 25s ./smoke "$B4_ARTIFACTS/device-output.bin"
