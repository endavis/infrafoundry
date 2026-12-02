#!/bin/bash
# Reverse proxy node step. Runs on the proxy VM as root, piped over ssh after the lines
# RP_CADDYFILE_B64=<base64 Caddyfile or empty>, RP_CERT_DIR=<dir> and RP_CAS=<name:base64 pairs,
# comma separated, or empty>. Idempotent: installs Caddy if missing, ensures the certificate
# directory, installs the backend CA files as <dir>/backend-ca-<name>.pem, and replaces the
# Caddyfile and reloads Caddy only when the Caddyfile or a CA differs from the live one. A
# failed validate restores the previous CA files; CA files of removed routes are deleted.
#
# Exit codes: 0 done or unchanged; 3 certificate files are missing; other: failure.

set -euo pipefail

CADDYFILE_B64="${RP_CADDYFILE_B64:-}"
CERT_DIR="${RP_CERT_DIR:?RP_CERT_DIR is not set}"
CADDYFILE_PATH="${RP_CADDYFILE_PATH:-/etc/caddy/Caddyfile}"
CAS="${RP_CAS:-}"

[[ "${CADDYFILE_B64}" =~ ^[A-Za-z0-9+/=]*$ ]] || { echo "ERROR: malformed Caddyfile payload" >&2; exit 1; }
[[ "${CERT_DIR}" =~ ^/[A-Za-z0-9._/-]*$ ]] || { echo "ERROR: invalid certificate directory" >&2; exit 1; }
[[ "${CAS}" =~ ^([a-z0-9-]+:[A-Za-z0-9+/=]+)?(,[a-z0-9-]+:[A-Za-z0-9+/=]+)*$ ]] \
    || { echo "ERROR: malformed CA payload" >&2; exit 1; }

if ! command -v caddy >/dev/null 2>&1; then
    if ! command -v apt-get >/dev/null 2>&1; then
        echo "ERROR: caddy is missing and this system is not apt-based" >&2
        exit 1
    fi
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y caddy
fi

install -d -o root -g caddy -m 0750 "${CERT_DIR}"

if [ -z "${CADDYFILE_B64}" ]; then
    echo "no Caddyfile to install"
    exit 0
fi

tmp=$(mktemp)
catmp=$(mktemp -d)
trap 'rm -f "${tmp}"; rm -rf "${catmp}"' EXIT
printf '%s' "${CADDYFILE_B64}" | base64 -d >"${tmp}"

if [ ! -s "${CERT_DIR}/proxy.fullchain.pem" ] || [ ! -s "${CERT_DIR}/proxy.key" ]; then
    echo "certificate files missing in ${CERT_DIR}; run 'foundry certs issue'" >&2
    exit 3
fi

# Decode each backend CA and note which differ from the installed file.
ca_names=()
ca_changed=()
if [ -n "${CAS}" ]; then
    IFS=',' read -r -a ca_pairs <<<"${CAS}"
    for pair in "${ca_pairs[@]}"; do
        ca_name="${pair%%:*}"
        printf '%s' "${pair#*:}" | base64 -d >"${catmp}/${ca_name}.pem"
        ca_names+=("${ca_name}")
        if ! cmp -s "${catmp}/${ca_name}.pem" "${CERT_DIR}/backend-ca-${ca_name}.pem"; then
            ca_changed+=("${ca_name}")
        fi
    done
fi

caddyfile_changed=1
if [ -f "${CADDYFILE_PATH}" ] && cmp -s "${tmp}" "${CADDYFILE_PATH}"; then
    caddyfile_changed=0
fi

if [ "${caddyfile_changed}" -eq 0 ] && [ "${#ca_changed[@]}" -eq 0 ]; then
    echo "Caddyfile unchanged"
    exit 0
fi

# Install the changed CAs first, as the validate reads them; restore them if it fails.
for ca_name in "${ca_changed[@]}"; do
    ca_file="${CERT_DIR}/backend-ca-${ca_name}.pem"
    if [ -f "${ca_file}" ]; then
        cp -p "${ca_file}" "${ca_file}.bak"
    fi
    install -o root -g caddy -m 0640 "${catmp}/${ca_name}.pem" "${ca_file}"
done

if ! caddy validate --adapter caddyfile --config "${tmp}"; then
    for ca_name in "${ca_changed[@]}"; do
        ca_file="${CERT_DIR}/backend-ca-${ca_name}.pem"
        if [ -f "${ca_file}.bak" ]; then
            mv -f "${ca_file}.bak" "${ca_file}"
        else
            rm -f "${ca_file}"
        fi
    done
    echo "ERROR: caddy validate failed; the previous CA files are restored" >&2
    exit 1
fi

if [ "${caddyfile_changed}" -eq 1 ]; then
    install -o root -g caddy -m 0640 "${tmp}" "${CADDYFILE_PATH}.new"
    mv -f "${CADDYFILE_PATH}.new" "${CADDYFILE_PATH}"
fi

systemctl enable caddy
if systemctl is-active --quiet caddy; then
    systemctl reload caddy
else
    systemctl restart caddy
fi

# Tidy: the backups, and CA files of routes that are gone.
for ca_name in "${ca_changed[@]}"; do
    rm -f "${CERT_DIR}/backend-ca-${ca_name}.pem.bak"
done
for ca_file in "${CERT_DIR}"/backend-ca-*.pem; do
    [ -e "${ca_file}" ] || continue
    ca_name="${ca_file##*/backend-ca-}"
    ca_name="${ca_name%.pem}"
    keep=0
    for wanted in "${ca_names[@]}"; do
        if [ "${wanted}" = "${ca_name}" ]; then
            keep=1
        fi
    done
    if [ "${keep}" -eq 0 ]; then
        rm -f "${ca_file}"
    fi
done
echo "Caddyfile installed and Caddy reloaded"
