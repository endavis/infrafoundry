#!/bin/bash
# k3s pod DNS — after_apply handler (Proxmox variant)
#
# With k3s_pod_dns_search: none, pipes k3s-dns-node.sh to the server and then each
# agent as root, so pods get a resolv.conf without the node's LAN search domain.
# A node whose files changed restarts its k3s unit; the handler waits for it to
# come back, then restarts CoreDNS (it reads the kubelet's resolv-conf too).
# With the default value it does nothing and opens no connection. Switching back
# to default does not remove the drop-in from the nodes.
#
# Workflow after_apply handlers get no package variables, so the blueprint
# passes everything through its env: block:
#   K3S_SERVER_IP, K3S_SERVER_NAME, K3S_JUMPHOST (empty = ssh directly),
#   K3S_AGENT_NAMES, K3S_AGENT_IPS (comma-separated, same order),
#   K3S_POD_DNS_SEARCH (default|none),
#   K3S_KNOWN_HOSTS (the pinned SSH host keys, ";"-separated known_hosts lines)
#
# The handler has continue_on_error, so a failure is appended to
# INFRAFOUNDRY_WARNINGS_FILE and the step is retried on the next apply.

set -euo pipefail

BLUEPRINT_DIR="${INFRAFOUNDRY_BLUEPRINT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"

MODE="${K3S_POD_DNS_SEARCH:-default}"
case "${MODE}" in
    default)
        echo "k3s pod DNS step is disabled (k3s_pod_dns_search is default)"
        exit 0
        ;;
    none) ;;
    *)
        echo "ERROR: invalid K3S_POD_DNS_SEARCH '${MODE}' (default or none)" >&2
        exit 1
        ;;
esac

SERVER_IP="${K3S_SERVER_IP:-}"
if [ -z "${SERVER_IP}" ]; then
    echo "ERROR: K3S_SERVER_IP is not set" >&2
    exit 1
fi
SERVER_NAME="${K3S_SERVER_NAME:-${SERVER_IP}}"
JUMPHOST="${K3S_JUMPHOST:-}"

# These values are spliced into ssh command strings; restrict their characters.
if ! [[ "${SERVER_IP}" =~ ^[A-Za-z0-9.:-]+$ ]]; then
    echo "ERROR: invalid K3S_SERVER_IP '${SERVER_IP}'" >&2
    exit 1
fi
if [ -n "${JUMPHOST}" ] && ! [[ "${JUMPHOST}" =~ ^[A-Za-z0-9._@:-]+$ ]]; then
    echo "ERROR: invalid K3S_JUMPHOST '${JUMPHOST}'" >&2
    exit 1
fi

AGENT_NAMES=()
AGENT_IPS=()
_names=()
_ips=()
IFS=',' read -r -a _names <<< "${K3S_AGENT_NAMES:-}" || true
IFS=',' read -r -a _ips <<< "${K3S_AGENT_IPS:-}" || true
for _n in ${_names[@]+"${_names[@]}"}; do
    if [ -n "${_n}" ]; then AGENT_NAMES+=("${_n}"); fi
done
for _i in ${_ips[@]+"${_ips[@]}"}; do
    if [ -n "${_i}" ]; then AGENT_IPS+=("${_i}"); fi
done
if [ "${#AGENT_NAMES[@]}" -ne "${#AGENT_IPS[@]}" ]; then
    echo "ERROR: K3S_AGENT_NAMES and K3S_AGENT_IPS differ in length" >&2
    exit 1
fi
for _n in ${AGENT_NAMES[@]+"${AGENT_NAMES[@]}"}; do
    if ! [[ "${_n}" =~ ^[A-Za-z0-9._-]+$ ]]; then
        echo "ERROR: invalid agent name '${_n}'" >&2
        exit 1
    fi
done
for _i in ${AGENT_IPS[@]+"${AGENT_IPS[@]}"}; do
    if ! [[ "${_i}" =~ ^[A-Za-z0-9.:-]+$ ]]; then
        echo "ERROR: invalid agent IP '${_i}'" >&2
        exit 1
    fi
done

# shellcheck source=k3s-lib.sh
source "${BLUEPRINT_DIR}/scripts/proxmox/k3s-lib.sh"
trap 'k3s_ssh_cleanup' EXIT

NODE_SCRIPT="${BLUEPRINT_DIR}/scripts/proxmox/k3s-dns-node.sh"

warn() {
    if [ -n "${INFRAFOUNDRY_WARNINGS_FILE:-}" ]; then
        printf '{"source": "k3s-dns", "message": "%s"}\n' "$1" >> "${INFRAFOUNDRY_WARNINGS_FILE}"
    fi
}

# fail MESSAGE RC: record a warning (with the manual CoreDNS hint) and exit RC.
fail() {
    warn "$1; it is retried on the next apply. If a node was changed, restart CoreDNS by hand: kubectl -n kube-system rollout restart deployment/coredns"
    exit "$2"
}

echo "=== k3s pod DNS ==="
echo "Server: ${SERVER_NAME} (${SERVER_IP})"
echo "Jumphost: ${JUMPHOST:-<direct>}"

any_changed=0

rc=0
out=$(remote_root_cmd "${SERVER_IP}" "bash -s k3s" < "${NODE_SCRIPT}") || rc=$?
echo "${out}"
[ "${rc}" -eq 0 ] || fail "k3s pod DNS step failed on the server (exit ${rc})" "${rc}"
if grep -q '^k3s-dns: changed$' <<< "${out}"; then
    any_changed=1
    echo "Waiting for the API server after the restart"
    ready=0
    for _ in $(seq 1 30); do
        if remote_kubectl "${SERVER_IP}" "kubectl get --raw=/readyz" >/dev/null 2>&1; then
            ready=1
            break
        fi
        sleep "${K3S_DNS_POLL_SECONDS:-5}"
    done
    [ "${ready}" -eq 1 ] || fail "the API server was not ready after the k3s pod DNS restart" 1
fi

for idx in ${AGENT_IPS[@]+"${!AGENT_IPS[@]}"}; do
    name="${AGENT_NAMES[${idx}]}"
    ip="${AGENT_IPS[${idx}]}"
    echo "Agent: ${name} (${ip})"
    rc=0
    out=$(remote_root_cmd "${ip}" "bash -s k3s-agent" < "${NODE_SCRIPT}") || rc=$?
    echo "${out}"
    [ "${rc}" -eq 0 ] || fail "k3s pod DNS step failed on ${name} (exit ${rc})" "${rc}"
    if grep -q '^k3s-dns: changed$' <<< "${out}"; then
        any_changed=1
        rc=0
        remote_kubectl "${SERVER_IP}" "kubectl wait --for=condition=Ready node/${name} --timeout=180s" || rc=$?
        [ "${rc}" -eq 0 ] || fail "node ${name} was not Ready after the k3s pod DNS restart" "${rc}"
    fi
done

if [ "${any_changed}" -eq 1 ]; then
    rc=0
    remote_kubectl "${SERVER_IP}" "kubectl -n kube-system rollout restart deployment/coredns" || rc=$?
    if [ "${rc}" -eq 0 ]; then
        remote_kubectl "${SERVER_IP}" "kubectl -n kube-system rollout status deployment/coredns --timeout=180s" || rc=$?
    fi
    [ "${rc}" -eq 0 ] || fail "the CoreDNS restart failed (exit ${rc})" "${rc}"
    echo "Existing pods keep their old /etc/resolv.conf until recreated: CronJob pods pick it up on the next run, Deployments need 'kubectl rollout restart'."
fi
echo "=== k3s pod DNS done ==="
