#!/bin/bash
# k3s kubeconfig fetch — before_plan / before_apply handler (OCI variant, #1848)
#
# A controller that did not run the k3s install has no kubeconfig for the cluster, so the
# kubernetes provider falls back to localhost. When the kubeconfig at K3S_KUBECONFIG is
# missing (or K3S_KUBECONFIG_REFRESH is true) this reads /etc/rancher/k3s/k3s.yaml from the
# control node over the pinned SSH channel (directly over the tailnet), points its server
# address at the node, and installs it atomically with mode 0600.
# A present kubeconfig with no refresh exits 0 before any ssh call.
#
# Workflow handlers get no package variables, so the blueprint passes the values in env:
#   K3S_CONTROL_NAME, K3S_TAILNET, K3S_KNOWN_HOSTS (";"-separated),
#   K3S_KUBECONFIG, K3S_KUBECONFIG_REFRESH (true/1/yes replaces an existing file)
#
# The handler has continue_on_error: before the cluster exists the fetch fails non-fatally.

set -euo pipefail

BLUEPRINT_DIR="${INFRAFOUNDRY_BLUEPRINT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
# shellcheck source=../k3s-kubeconfig-lib.sh
source "${BLUEPRINT_DIR}/scripts/k3s-kubeconfig-lib.sh"
# shellcheck source=k3s-lib.sh
source "${BLUEPRINT_DIR}/scripts/oci/k3s-lib.sh"

CONTROL_NAME="${K3S_CONTROL_NAME:-}"
if [ -z "${CONTROL_NAME}" ]; then
    echo "ERROR: K3S_CONTROL_NAME is not set" >&2
    exit 1
fi
TAILNET="${K3S_TAILNET:-}"
if ! [[ "${CONTROL_NAME}" =~ ^[A-Za-z0-9.-]+$ ]]; then
    echo "ERROR: invalid K3S_CONTROL_NAME '${CONTROL_NAME}'" >&2
    exit 1
fi
if [ -n "${TAILNET}" ] && ! [[ "${TAILNET}" =~ ^[A-Za-z0-9.-]+$ ]]; then
    echo "ERROR: invalid K3S_TAILNET '${TAILNET}'" >&2
    exit 1
fi
CONTROL_HOST=$(host_fqdn "${CONTROL_NAME}")

kc_resolve_dest || exit 1
kc_needed || exit 0

trap 'kc_cleanup; k3s_ssh_cleanup' EXIT
k3s_pin_host_keys || { kc_warn "no pinned SSH host keys; run 'foundry secrets host-keys --env <env>'"; exit 1; }

echo "=== k3s kubeconfig fetch ==="
echo "Control: ${CONTROL_NAME} (${CONTROL_HOST})"

kc_prepare_temp

rc=0
# shellcheck disable=SC2086  # K3S_SSH is a command string with options
${K3S_SSH} -o BatchMode=yes "${K3S_LOGIN_USER}@${CONTROL_HOST}" "sudo cat /etc/rancher/k3s/k3s.yaml" \
    </dev/null >"${KC_RAW}" 2>"${KC_ERR}" || rc=$?
if [ "${rc}" -ne 0 ]; then
    kc_fail "${CONTROL_NAME}" "${CONTROL_HOST}" "${rc}"
    exit "${rc}"
fi

sed "s|server: https://127.0.0.1:6443|server: https://${CONTROL_HOST}:6443|" "${KC_RAW}" >"${KC_OUT}"
kc_install || exit 1
echo "=== k3s kubeconfig fetch done ==="
