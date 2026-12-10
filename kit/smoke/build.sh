#!/usr/bin/env bash
set -eo pipefail
source ./activate-cann.sh
g++ -std=c++17 -O2 smoke.cpp -I"$ASCEND_HOME_PATH/include" \
  -L"$ASCEND_HOME_PATH/lib64" -lascendcl -o smoke
