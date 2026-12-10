#!/usr/bin/env bash
# Refresh every GitCode account found in the pool account directory.
set -u

ACCOUNTS="${GITCODE_ACCOUNT_DIR:-$HOME/.config/b4pool/default/accounts}"
KIT="${B4POOL_KIT:-$HOME/.local/share/910b4-pool/kit}"
PYTHON="${B4POOL_PYTHON:-$HOME/.config/b4pool/default/.venv/bin/python}"

if [[ ! -d "$ACCOUNTS" ]]; then
    echo "account directory not found: $ACCOUNTS" >&2
    exit 1
fi
if [[ ! -x "$PYTHON" ]]; then
    echo "python not found: $PYTHON" >&2
    exit 1
fi

status=0
for oauth in "$ACCOUNTS"/*.oauth; do
    [[ -e "$oauth" ]] || continue
    account="$(basename "$oauth" .oauth)"
    echo "== $account"
    "$PYTHON" "$KIT/refresh_tokens.py" --account "$account" || status=1
done
exit "$status"
