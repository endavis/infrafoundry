#!/bin/bash
# k3s pod DNS — node-side script (Proxmox variant)
#
# Runs as root on a k3s server or agent node; the after_apply handler pipes it
# over ssh (`bash -s <service>`). Gives the kubelet a resolv.conf without the
# node's LAN search domain, so pods do not inherit it:
#   1. <dir>/resolv.conf: the node's own nameservers, no `search` line
#   2. <dir>/config.yaml.d/50-infrafoundry-dns.yaml: `resolv-conf: <that file>`
#   3. restart the unit, only when a file changed
# It never installs k3s and is idempotent. Prints `k3s-dns: changed` or
# `k3s-dns: no change` as its last line on success.
#
# Arguments (all but $1 exist for tests only):
#   $1  service: k3s or k3s-agent
#   $2  config directory        (default /etc/rancher/k3s)
#   $3  node resolv.conf        (default /etc/resolv.conf)
#   $4  fallback resolv.conf    (default /run/systemd/resolve/resolv.conf)
#   $5  install marker          (default /usr/local/bin/k3s)
#   $6  systemd unit file       (default /etc/systemd/system/$1.service)

set -euo pipefail

SERVICE="${1:-}"
case "${SERVICE}" in
    k3s | k3s-agent) ;;
    *)
        echo "ERROR: service must be k3s or k3s-agent, got '${SERVICE}'" >&2
        exit 2
        ;;
esac
CONFIG_DIR="${2:-/etc/rancher/k3s}"
NODE_RESOLV="${3:-/etc/resolv.conf}"
FALLBACK_RESOLV="${4:-/run/systemd/resolve/resolv.conf}"
MARKER="${5:-/usr/local/bin/k3s}"
UNIT_FILE="${6:-/etc/systemd/system/${SERVICE}.service}"

if [ ! -e "${MARKER}" ]; then
    echo "ERROR: ${MARKER} not found; this step never installs k3s" >&2
    exit 3
fi
if [ -f "${UNIT_FILE}" ] && grep -q -- '--resolv-conf' "${UNIT_FILE}"; then
    echo "ERROR: ${UNIT_FILE} sets --resolv-conf; command-line flags override config.yaml.d," >&2
    echo "       so remove it from k3s_server_args before using k3s_pod_dns_search: none" >&2
    exit 4
fi

# nameservers FILE: up to 3 non-loopback IP-shaped nameserver values.
nameservers() {
    [ -f "$1" ] || return 0
    awk '$1 == "nameserver" && NF >= 2 { print $2 }' "$1" \
        | { grep -E '^([0-9]{1,3}\.){3}[0-9]{1,3}$|^[0-9A-Fa-f:]+$' || true; } \
        | { grep -Ev '^127\.|^::1$' || true; } \
        | head -n 3
}

servers="$(nameservers "${NODE_RESOLV}")"
if [ -z "${servers}" ]; then
    servers="$(nameservers "${FALLBACK_RESOLV}")"
fi
if [ -z "${servers}" ]; then
    echo "ERROR: no usable nameserver in ${NODE_RESOLV} or ${FALLBACK_RESOLV}" >&2
    exit 5
fi

RESOLV_FILE="${CONFIG_DIR}/resolv.conf"
DROPIN_DIR="${CONFIG_DIR}/config.yaml.d"
DROPIN_FILE="${DROPIN_DIR}/50-infrafoundry-dns.yaml"

want_resolv="# Managed by InfraFoundry (k3s-dns). Used by the kubelet for pod DNS."
while IFS= read -r ns; do
    want_resolv+=$'\n'"nameserver ${ns}"
done <<< "${servers}"
want_dropin="# Managed by InfraFoundry (k3s-dns role)"$'\n'"resolv-conf: ${RESOLV_FILE}"

changed=0
# write_if_changed FILE CONTENT: write CONTENT (mode 0644) only when it differs.
write_if_changed() {
    local file="$1" content="$2"
    if [ -f "${file}" ] && [ "$(cat "${file}")" = "${content}" ]; then
        return 0
    fi
    printf '%s\n' "${content}" > "${file}"
    chmod 0644 "${file}"
    changed=1
}

mkdir -p "${DROPIN_DIR}"
write_if_changed "${RESOLV_FILE}" "${want_resolv}"
write_if_changed "${DROPIN_FILE}" "${want_dropin}"

if [ "${changed}" -eq 1 ]; then
    systemctl restart "${SERVICE}"
    echo "k3s-dns: changed"
else
    echo "k3s-dns: no change"
fi
