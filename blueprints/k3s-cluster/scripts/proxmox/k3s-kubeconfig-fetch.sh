#!/bin/bash
# k3s kubeconfig fetch — before_plan / before_apply handler (Proxmox variant, #1848)
#
# A controller that did not run the k3s install has no kubeconfig for the cluster, so the
# kubernetes provider falls back to localhost. When the kubeconfig at K3S_KUBECONFIG is
# missing (or K3S_KUBECONFIG_REFRESH is true) this reads /etc/rancher/k3s/k3s.yaml from the
# server node over the pinned SSH channel (through the jumphost when set), points its
# server address at the node, and installs it atomically with mode 0600.
# A present kubeconfig with no refresh exits 0 before any ssh call.
#
# Workflow handlers get no package variables, so the blueprint passes the values in env:
#   K3S_SERVER_IP, K3S_SERVER_NAME, K3S_JUMPHOST (empty = ssh directly),
#   K3S_KNOWN_HOSTS (pinned host keys, ";"-separated), K3S_KUBECONFIG,
#   K3S_KUBECONFIG_REFRESH (true/1/yes replaces an existing file)
#
# The handler has continue_on_error: before the cluster exists the fetch fails non-fatally.

set -euo pipefail

BLUEPRINT_DIR="${INFRAFOUNDRY_BLUEPRINT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
# shellcheck source=../k3s-kubeconfig-lib.sh
source "${BLUEPRINT_DIR}/scripts/k3s-kubeconfig-lib.sh"

SERVER_IP="${K3S_SERVER_IP:-}"
if [ -z "${SERVER_IP}" ]; then
    echo "ERROR: K3S_SERVER_IP is not set" >&2
    exit 1
fi
SERVER_NAME="${K3S_SERVER_NAME:-${SERVER_IP}}"
JUMPHOST="${K3S_JUMPHOST:-}"

# These values are spliced into ssh command strings and sed; restrict their characters.
if ! [[ "${SERVER_IP}" =~ ^[A-Za-z0-9.:-]+$ ]]; then
    echo "ERROR: invalid K3S_SERVER_IP '${SERVER_IP}'" >&2
    exit 1
fi
if [ -n "${JUMPHOST}" ] && ! [[ "${JUMPHOST}" =~ ^[A-Za-z0-9._@:-]+$ ]]; then
    echo "ERROR: invalid K3S_JUMPHOST '${JUMPHOST}'" >&2
    exit 1
fi

kc_resolve_dest || exit 1
# Decide before sourcing k3s-lib.sh: sourcing it stages known_hosts on the jumphost over ssh.
kc_needed || exit 0

if [ -z "${K3S_KNOWN_HOSTS:-${INFRAFOUNDRY_VAR_ssh_known_hosts:-}}" ]; then
    echo "ERROR: no pinned SSH host keys (K3S_KNOWN_HOSTS / ssh_known_hosts is empty)." >&2
    echo "       Run 'foundry secrets host-keys --env <env>' and re-apply." >&2
    kc_warn "no pinned SSH host keys; run 'foundry secrets host-keys --env <env>'"
    exit 1
fi

# shellcheck source=proxmox/k3s-lib.sh
source "${BLUEPRINT_DIR}/scripts/proxmox/k3s-lib.sh"
trap 'kc_cleanup; k3s_ssh_cleanup' EXIT

echo "=== k3s kubeconfig fetch ==="
echo "Server: ${SERVER_NAME} (${SERVER_IP})"
echo "Jumphost: ${JUMPHOST:-<direct>}"

kc_prepare_temp

rc=0
remote_root_cmd "${SERVER_IP}" "cat /etc/rancher/k3s/k3s.yaml" </dev/null >"${KC_RAW}" 2>"${KC_ERR}" || rc=$?
if [ "${rc}" -ne 0 ]; then
    kc_fail "${SERVER_NAME}" "${SERVER_IP}" "${rc}"
    exit "${rc}"
fi

sed "s|127.0.0.1|${SERVER_IP}|g" "${KC_RAW}" >"${KC_OUT}"
kc_install || exit 1
echo "=== k3s kubeconfig fetch done ==="
