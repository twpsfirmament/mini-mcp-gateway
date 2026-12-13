#!/usr/bin/env bash
# Generates a private CA plus one certificate for each side of the APISIX <-> gateway mTLS link.
set -euo pipefail

OUT="${1:-certs}"
DAYS=365
mkdir -p "$OUT"
cd "$OUT"

openssl req -x509 -newkey rsa:2048 -nodes -days "$DAYS" \
  -subj "/CN=mini-mcp-gateway-ca" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -keyout ca.key -out ca.crt

# name, common name, subjectAltName, extendedKeyUsage
issue() {
  openssl req -newkey rsa:2048 -nodes -subj "/CN=$2" -keyout "$1.key" -out "$1.csr"
  printf "subjectAltName=%s\nextendedKeyUsage=%s\n" "$3" "$4" > "$1.ext"
  openssl x509 -req -in "$1.csr" -CA ca.crt -CAkey ca.key -CAcreateserial \
    -days "$DAYS" -extfile "$1.ext" -out "$1.crt"
  rm "$1.csr" "$1.ext"
}

# APISIX checks this name, so it must match upstreamHost in the ApisixUpstream.
issue gateway mcp-gateway DNS:mcp-gateway.mcp.svc serverAuth
# ghostunnel only accepts clients with this CN (--allow-cn apisix).
issue apisix apisix DNS:apisix clientAuth

chmod 600 ./*.key
