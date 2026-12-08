#!/bin/bash
# Reverse proxy config — after_apply handler.
#
# Renders the Caddyfile from the routes, sends it to the proxy VM with the node script and
# lets the node validate it and reload Caddy only when it changed. Runs on every apply, so a
# route change reaches the VM. The handler gets no package variables; the blueprint passes
# RP_VM_NAME, RP_IP, RP_JUMPHOST (empty = ssh directly), RP_SSH_USER, RP_KNOWN_HOSTS (the
# pinned SSH host keys), RP_AUTOMATION_KEY and RP_AUTOMATION_PUBLIC_KEY (both optional and both
# secret:// URIs the handler resolves, see below), RP_DOMAIN, RP_CERT_DIR, RP_ROUTES and RP_ALLOWED (JSON) in env. The
# handler also gets INFRAFOUNDRY_PACKAGE_DIR, where the routes' trusted_ca files are read; they
# travel to the node as RP_CAS (name:base64 pairs). The renderer writes them as files into a
# private temp directory (--cas-dir) and this script builds RP_CAS from those files.
#
# RP_AUTOMATION_KEY, when set, is an unencrypted private key the handler has already resolved from
# its secret:// URI; the lib loads it into a private ssh-agent over stdin and drops it, so it is
# never written to disk, logged or put in an argument list. Without it ssh uses the operator's
# agent. RP_AUTOMATION_PUBLIC_KEY is installed once if the VM refuses the key (see the lib).
#
# The handler has continue_on_error, so a failure is appended to INFRAFOUNDRY_WARNINGS_FILE
# and the step is retried on the next apply.

set -euo pipefail

BLUEPRINT_DIR="${INFRAFOUNDRY_BLUEPRINT_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"

warn() {
    if [ -n "${INFRAFOUNDRY_WARNINGS_FILE:-}" ]; then
        printf '{"source": "reverse-proxy-config", "message": "%s"}\n' "$1" >> "${INFRAFOUNDRY_WARNINGS_FILE}"
    fi
}

fail() {
    echo "ERROR: $1" >&2
    warn "$1"
    exit 1
}

RP_IP="${RP_IP:-}"
RP_VM_NAME="${RP_VM_NAME:-${RP_IP}}"
RP_JUMPHOST="${RP_JUMPHOST:-}"
RP_SSH_USER="${RP_SSH_USER:-ansible}"
RP_CERT_DIR="${RP_CERT_DIR:-/etc/ssl/infrafoundry}"
RP_AUTOMATION_KEY="${RP_AUTOMATION_KEY:-}"
RP_AUTOMATION_PUBLIC_KEY="${RP_AUTOMATION_PUBLIC_KEY:-}"
# Keep the key in this shell only: child processes (python, base64, ssh) do not inherit it.
export -n RP_AUTOMATION_KEY

# These values are spliced into ssh command strings and the node payload; restrict them.
[[ "${RP_IP}" =~ ^[A-Za-z0-9.:-]+$ ]] || fail "invalid RP_IP"
[[ "${RP_VM_NAME}" =~ ^[A-Za-z0-9._-]+$ ]] || fail "invalid RP_VM_NAME"
[[ "${RP_SSH_USER}" =~ ^[a-z_][a-z0-9_-]*$ ]] || fail "invalid RP_SSH_USER"
if [ -n "${RP_JUMPHOST}" ] && ! [[ "${RP_JUMPHOST}" =~ ^[A-Za-z0-9._@:-]+$ ]]; then
    fail "invalid RP_JUMPHOST"
fi
[[ "${RP_CERT_DIR}" =~ ^/[A-Za-z0-9._/-]*$ ]] || fail "invalid RP_CERT_DIR"
# The messages below never include the key.
if [ -n "${RP_AUTOMATION_KEY}" ]; then
    if [[ "${RP_AUTOMATION_KEY}" == secret://* ]]; then
        fail "RP_AUTOMATION_KEY is an unresolved secret:// URI; check the secret exists in the environment"
    fi
    [[ "${RP_AUTOMATION_KEY}" == *"-----BEGIN "*"PRIVATE KEY-----"* ]] \
        || fail "RP_AUTOMATION_KEY is not a private key (no PEM header)"
fi
if [[ "${RP_AUTOMATION_PUBLIC_KEY}" == secret://* ]]; then
    fail "RP_AUTOMATION_PUBLIC_KEY is an unresolved secret:// URI; check the secret exists in the environment"
fi
if [ -n "${RP_AUTOMATION_PUBLIC_KEY}" ] \
    && ! [[ "${RP_AUTOMATION_PUBLIC_KEY}" =~ ^(ssh-ed25519|ecdsa-sha2-nistp256|ssh-rsa)\ [A-Za-z0-9+/]+={0,3}(\ [A-Za-z0-9._@-]+)?$ ]]; then
    fail "invalid RP_AUTOMATION_PUBLIC_KEY"
fi

echo "=== reverse proxy config ==="
echo "Proxy: ${RP_VM_NAME} (${RP_IP})"
echo "Jumphost: ${RP_JUMPHOST:-<direct>}"
if [ -n "${RP_AUTOMATION_KEY}" ]; then
    echo "Auth: automation key"
else
    echo "Auth: ssh agent"
fi

CADDYFILE=$(python3 -I "${BLUEPRINT_DIR}/scripts/reverse-proxy-caddyfile.py") \
    || fail "the routes are invalid; see the error above"

CAS_DIR=$(mktemp -d)
trap 'rm -rf "${CAS_DIR}"; if declare -F rp_ssh_cleanup >/dev/null; then rp_ssh_cleanup; fi' EXIT
python3 -I "${BLUEPRINT_DIR}/scripts/reverse-proxy-caddyfile.py" --cas-dir "${CAS_DIR}" \
    || fail "a route's trusted_ca is invalid; see the error above"
RP_CAS=""
export LC_COLLATE=C # the glob then sorts by name, byte-wise
for ca_file in "${CAS_DIR}"/*.pem; do
    [ -e "${ca_file}" ] || continue
    ca_name=$(basename "${ca_file}" .pem)
    RP_CAS="${RP_CAS:+${RP_CAS},}${ca_name}:$(base64 -w0 < "${ca_file}")"
done
[[ "${RP_CAS}" =~ ^([a-z0-9-]+:[A-Za-z0-9+/=]+)?(,[a-z0-9-]+:[A-Za-z0-9+/=]+)*$ ]] \
    || fail "the trusted CA payload is malformed"

# Without a site block there is nothing to serve: only ensure Caddy and the cert directory.
CADDYFILE_B64=""
if printf '%s\n' "${CADDYFILE}" | grep -q '^https://'; then
    CADDYFILE_B64=$(printf '%s\n' "${CADDYFILE}" | base64 | tr -d '\n')
else
    RP_CAS=""
    echo "no routes: only Caddy and the certificate directory are ensured"
fi

# shellcheck source=reverse-proxy-lib.sh
source "${BLUEPRINT_DIR}/scripts/reverse-proxy-lib.sh"

WAIT_ERR=$(mktemp)
trap 'rm -rf "${CAS_DIR}"; rm -f "${WAIT_ERR}"; rp_ssh_cleanup' EXIT
MAX_WAIT=300
ELAPSED=0
KEY_INSTALL_TRIED=0
while ! remote_cmd "${RP_IP}" "echo ready" >"${WAIT_ERR}" 2>&1; do
    if rp_host_key_error "${WAIT_ERR}"; then
        sed 's/^/    /' "${WAIT_ERR}" >&2
        fail "the pinned SSH host key does not match; run 'foundry secrets host-keys --env <env>'"
    fi
    # A VM built before the automation key existed lacks its public half: install it once
    # through the operator's ssh agent, then retry with the key.
    if [ "${RP_AUTOMATION}" -eq 1 ] && [ -n "${RP_AUTOMATION_PUBLIC_KEY}" ] \
        && [ "${KEY_INSTALL_TRIED}" -eq 0 ] && rp_auth_error "${WAIT_ERR}"; then
        KEY_INSTALL_TRIED=1
        echo "  The automation key is refused; installing its public key through the ssh agent (once)"
        if ! rp_install_automation_key "${RP_IP}" >"${WAIT_ERR}" 2>&1; then
            sed 's/^/    /' "${WAIT_ERR}" >&2
            fail "the automation key is refused and the ssh agent could not install it either; load the ssh agent or add the public key to ${RP_SSH_USER}'s authorized_keys"
        fi
        continue
    fi
    if [ "${ELAPSED}" -ge "${MAX_WAIT}" ]; then
        sed 's/^/    /' "${WAIT_ERR}" >&2
        fail "the proxy VM is not reachable after ${MAX_WAIT}s; it is retried on the next apply"
    fi
    echo "  Waiting for SSH... (${ELAPSED}s)"
    sleep 10
    ELAPSED=$((ELAPSED + 10))
done
remote_cmd "${RP_IP}" "sudo cloud-init status --wait >/dev/null 2>&1 || true"

rc=0
{
    printf 'RP_CADDYFILE_B64=%s\nRP_CERT_DIR=%s\nRP_CAS=%s\n' "${CADDYFILE_B64}" "${RP_CERT_DIR}" "${RP_CAS}"
    cat "${BLUEPRINT_DIR}/scripts/reverse-proxy-node.sh"
} | remote_root_cmd "${RP_IP}" "bash -s" || rc=$?
if [ "${rc}" -eq 3 ]; then
    warn "certificate files are missing on the proxy; run 'foundry certs issue --env <env>' then apply again"
    exit 3
elif [ "${rc}" -ne 0 ]; then
    warn "reverse proxy config step failed (exit ${rc}); it is retried on the next apply"
    exit "${rc}"
fi
echo "=== reverse proxy config done ==="
