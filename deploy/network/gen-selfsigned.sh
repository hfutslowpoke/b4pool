#!/usr/bin/env bash
# Generate a private LAN CA and a server certificate with SAN.
#
# Usage:
#   sudo bash deploy/network/gen-selfsigned.sh \
#     --host pool.lan --ip 192.168.1.50 --out /etc/b4pool/tls
#
# Output:
#   ca.crt / ca.key          local CA (distribute ca.crt, keep ca.key offline)
#   server.crt / server.key  API certificate
#
# The certificate contains DNS:<host> and/or IP:<ip>, so clients can verify
# the hostname they actually use.  Do not use this for a public service.
set -euo pipefail
umask 077

host=""
ip=""
out=""
force=0

usage() {
    cat >&2 <<'EOF'
usage: gen-selfsigned.sh --host <dns-or-ip> [--ip <ipv4>] [--out <dir>] [--force]

  --host   DNS name or IPv4 address clients will use (required)
  --ip     extra IPv4 SAN, e.g. the LAN address behind the DNS name
  --out    output directory (default: current directory)
  --force  overwrite existing ca/server files
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --host) host="${2:-}"; shift 2 ;;
        --ip) ip="${2:-}"; shift 2 ;;
        --out) out="${2:-}"; shift 2 ;;
        --force) force=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "unknown argument: $1" >&2; usage; exit 2 ;;
    esac
done

[[ -n "$host" ]] || { usage; exit 2; }
command -v openssl >/dev/null || { echo "openssl is required" >&2; exit 1; }
out="${out:-$PWD}"
mkdir -p "$out"
cd "$out"

if [[ $force -eq 0 && ( -e ca.key || -e ca.crt || -e server.key || -e server.crt ) ]]; then
    echo "refusing to overwrite existing files in $out; use --force" >&2
    exit 1
fi

# Build the SAN list.  Keep it simple: DNS name or IPv4, plus one extra IPv4.
if [[ "$host" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    sans="IP:$host"
else
    sans="DNS:$host"
fi
if [[ -n "$ip" && "$ip" != "$host" ]]; then
    sans="$sans,IP:$ip"
fi

echo "creating local CA in $out"
openssl req -x509 -newkey rsa:4096 -nodes -sha256 -days 3650 \
    -keyout ca.key -out ca.crt \
    -subj "/CN=B4Pool Local CA" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" >/dev/null 2>&1

echo "creating server certificate for $sans"
openssl req -new -newkey rsa:2048 -nodes \
    -keyout server.key -out server.csr \
    -subj "/CN=$host" >/dev/null 2>&1

cat > server.ext <<EOF
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=$sans
EOF

openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
    -out server.crt -days 825 -sha256 -extfile server.ext >/dev/null 2>&1

rm -f server.csr server.ext ca.srl
chmod 600 ca.key server.key
chmod 644 ca.crt server.crt

openssl verify -CAfile ca.crt server.crt
openssl x509 -in server.crt -noout -subject -issuer -ext subjectAltName

cat <<EOF

Generated:
  CA certificate:   $out/ca.crt
  CA private key:   $out/ca.key        (keep offline, do not distribute)
  Server cert:      $out/server.crt
  Server key:       $out/server.key

API:
  --tls-cert $out/server.crt --tls-key $out/server.key

Client:
  --ca-file $out/ca.crt
EOF
