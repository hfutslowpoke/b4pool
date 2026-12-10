#!/usr/bin/env bash
# Verify a B4Pool HTTPS entry from the client side.
#
# Usage:
#   bash deploy/network/check-entry.sh --url https://pool.example.com/pool
#   bash deploy/network/check-entry.sh --url https://pool.lan --ca-file ./ca.crt
#   bash deploy/network/check-entry.sh --url https://pool.example.com \
#     --token b4p_...
#
# The token is only sent to /v1/whoami and is never printed.
set -euo pipefail

url=""
ca=""
token=""
insecure=0

usage() {
    cat >&2 <<'EOF'
usage: check-entry.sh --url <https-base> [--token b4p_...] [--ca-file <pem>] [--insecure]

  --url       API base URL, with or without /pool
  --token     optional Owner Token; adds a /v1/whoami check
  --ca-file   trust this CA for a private/LAN certificate
  --insecure  skip TLS verification (temporary testing only)
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --url) url="${2:-}"; shift 2 ;;
        --token) token="${2:-}"; shift 2 ;;
        --ca-file) ca="${2:-}"; shift 2 ;;
        --insecure) insecure=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "unknown argument: $1" >&2; usage; exit 2 ;;
    esac
done

[[ -n "$url" ]] || { usage; exit 2; }
command -v curl >/dev/null || { echo "curl is required" >&2; exit 1; }
url="${url%/}"

opts=(-fsS --max-time 20)
[[ -n "$ca" ]] && opts+=(--cacert "$ca")
[[ $insecure -eq 1 ]] && opts+=(-k)

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

echo "== healthz: $url/healthz"
if ! curl "${opts[@]}" "$url/healthz" -o "$tmp"; then
    echo "healthz failed" >&2
    exit 1
fi
cat "$tmp"
echo

echo "== public status: $url/v1/public/status"
if ! curl "${opts[@]}" "$url/v1/public/status" -o "$tmp"; then
    echo "public status failed" >&2
    exit 1
fi
head -c 800 "$tmp"
echo

if [[ -n "$token" ]]; then
    echo "== whoami: $url/v1/whoami"
    if ! curl "${opts[@]}" -H "Authorization: Bearer $token" "$url/v1/whoami" -o "$tmp"; then
        echo "whoami failed" >&2
        exit 1
    fi
    cat "$tmp"
    echo
fi

echo "entry check passed"
