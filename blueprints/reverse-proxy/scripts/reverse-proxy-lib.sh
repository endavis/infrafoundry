#!/bin/bash
# shellcheck shell=bash
# Pinned SSH helpers for the reverse-proxy scripts. Sourced, never run directly.
#
# The caller sets RP_JUMPHOST (it may be empty), RP_SSH_USER and RP_KNOWN_HOSTS before
# sourcing, all validated. The VM's SSH host key is pinned (#1581): RP_KNOWN_HOSTS holds
# ";"-separated "<name>,<address> ssh-ed25519 <key>" lines, and nothing but that file is
# trusted for the VM. Call rp_ssh_cleanup from the EXIT trap to remove what this file creates.
#
# Two ways to authenticate to the VM:
#   - agent mode (RP_AUTOMATION_KEY empty): the operator's ssh agent. With a jumphost the pinned
#     file is staged there (mode 0600) for the inner hop.
#   - automation mode (RP_AUTOMATION_KEY holds an unencrypted private key, already resolved by
#     the handler): the key goes over stdin into a private ssh-agent (a socket in a temp
#     directory) and is then dropped from the shell's variables; it never touches disk or an
#     argument list. ssh runs locally and verifies the pinned file itself; a jumphost is only
#     a ProxyCommand hop, so nothing is staged there. RP_AUTOMATION_PUBLIC_KEY, when set, is
#     installed once through the operator's agent if the VM refuses the key (a VM built
#     before the key existed).

JUMPHOST="${RP_JUMPHOST:-}"
JUMP_SSH="ssh -o StrictHostKeyChecking=yes -o ConnectTimeout=10"
JUMP_SSH_KEEPALIVE="${JUMP_SSH} -o ServerAliveInterval=30"

RP_KNOWN_HOSTS_FILE=$(mktemp)
RP_REMOTE_KNOWN_HOSTS=""
RP_AGENT_DIR=""
RP_AGENT_PID=""
RP_AUTOMATION=0
if [ -n "${RP_AUTOMATION_KEY:-}" ]; then
    RP_AUTOMATION=1
fi
# How long the private agent keeps the key, in seconds.
RP_AGENT_KEY_LIFETIME=3600

# Remove the local known_hosts file, the private agent with its directory, and the copy
# staged on the jumphost. Safe to call more than once.
rp_ssh_cleanup() {
    rm -f "${RP_KNOWN_HOSTS_FILE}"
    if [ -n "${RP_AGENT_PID}" ]; then
        kill "${RP_AGENT_PID}" >/dev/null 2>&1 || true
        wait "${RP_AGENT_PID}" >/dev/null 2>&1 || true
        RP_AGENT_PID=""
    fi
    if [ -n "${RP_AGENT_DIR}" ]; then
        rm -rf "${RP_AGENT_DIR}"
        RP_AGENT_DIR=""
    fi
    if [ -n "${RP_REMOTE_KNOWN_HOSTS}" ]; then
        ${JUMP_SSH} "${JUMPHOST}" "rm -f '${RP_REMOTE_KNOWN_HOSTS}'" >/dev/null 2>&1 || true
        RP_REMOTE_KNOWN_HOSTS=""
    fi
}

# True when the ssh error file FILE shows the pinned host key did not match: retrying
# cannot help.
rp_host_key_error() {
    grep -Eq 'Host key verification failed|REMOTE HOST IDENTIFICATION HAS CHANGED|No ED25519 host key is known' "$1"
}

# True when the ssh error file FILE shows the VM is still booting: sshd accepts, but
# pam_nologin refuses every unprivileged login until boot finishes. Not a refused key.
rp_booting_error() {
    grep -Eqi 'System is booting up|nologin|Unprivileged users are not permitted to log in yet' "$1"
}

# True when the ssh error file FILE shows the VM refused the offered key (a booting VM's
# "Permission denied" is not a refusal).
rp_auth_error() {
    ! rp_booting_error "$1" && grep -q 'Permission denied' "$1"
}

# Stage the pinned host keys on the jumphost, once, for the inner hop that runs there.
rp_stage_known_hosts() {
    if [ -z "${JUMPHOST}" ] || [ -n "${RP_REMOTE_KNOWN_HOSTS}" ]; then
        return 0
    fi
    RP_REMOTE_KNOWN_HOSTS=$(${JUMP_SSH} "${JUMPHOST}" 'umask 077; f=$(mktemp) && cat >"$f" && echo "$f"' <"${RP_KNOWN_HOSTS_FILE}") || {
        echo "ERROR: cannot stage the pinned host keys on ${JUMPHOST} (is the ssh-agent loaded?)" >&2
        RP_REMOTE_KNOWN_HOSTS=""
        rp_ssh_cleanup
        exit 1
    }
}

# Set SSH and SSH_KEEPALIVE: the strict, pinned ssh command for the operator's agent. With
# a jumphost it runs there, against the staged file.
rp_legacy_prepare() {
    local known_hosts="${RP_KNOWN_HOSTS_FILE}"
    if [ -n "${JUMPHOST}" ]; then
        rp_stage_known_hosts
        known_hosts="${RP_REMOTE_KNOWN_HOSTS}"
    fi
    SSH="ssh -o StrictHostKeyChecking=yes -o UserKnownHostsFile=${known_hosts} -o GlobalKnownHostsFile=/dev/null -o ConnectTimeout=10"
    SSH_KEEPALIVE="${SSH} -o ServerAliveInterval=30"
}

# Run a command on the VM through the operator's ssh agent. When JUMPHOST is set the inner
# ssh runs on the jumphost; otherwise ssh goes directly.
rp_legacy_remote_cmd() {
    local ip="$1"
    shift
    rp_legacy_prepare
    if [ -n "${JUMPHOST}" ]; then
        ${JUMP_SSH_KEEPALIVE} "${JUMPHOST}" "${SSH} ${RP_SSH_USER}@${ip} '$*'"
    else
        ${SSH_KEEPALIVE} "${RP_SSH_USER}@${ip}" "$*"
    fi
}

rp_legacy_remote_root_cmd() {
    local ip="$1"
    shift
    rp_legacy_prepare
    if [ -n "${JUMPHOST}" ]; then
        ${JUMP_SSH_KEEPALIVE} "${JUMPHOST}" "${SSH} ${RP_SSH_USER}@${ip} 'sudo bash -c \"$*\"'"
    else
        ${SSH_KEEPALIVE} "${RP_SSH_USER}@${ip}" "sudo bash -c \"$*\""
    fi
}

# Start a private ssh-agent and load the automation key into it over stdin. The key is then
# dropped from the shell. On failure nothing about the key is printed; cleanup runs and the
# script exits.
rp_start_automation_agent() {
    local i
    if ! command -v ssh-agent >/dev/null 2>&1 || ! command -v ssh-add >/dev/null 2>&1; then
        echo "ERROR: ssh-agent and ssh-add are required for the automation key" >&2
        unset RP_AUTOMATION_KEY
        rp_ssh_cleanup
        exit 1
    fi
    RP_AGENT_DIR=$(mktemp -d) || {
        RP_AGENT_DIR=""
        unset RP_AUTOMATION_KEY
        echo "ERROR: cannot create a directory for the private ssh-agent" >&2
        rp_ssh_cleanup
        exit 1
    }
    # -D keeps the agent in the foreground, so it stays in this script's process group.
    ssh-agent -D -a "${RP_AGENT_DIR}/agent.sock" >/dev/null 2>&1 &
    RP_AGENT_PID=$!
    for ((i = 0; i < 100; i++)); do
        if [ -e "${RP_AGENT_DIR}/agent.sock" ]; then
            break
        fi
        sleep 0.1
    done
    if [ ! -e "${RP_AGENT_DIR}/agent.sock" ]; then
        unset RP_AUTOMATION_KEY
        echo "ERROR: the private ssh-agent did not start" >&2
        rp_ssh_cleanup
        exit 1
    fi
    if ! printf '%s\n' "${RP_AUTOMATION_KEY}" \
        | SSH_AUTH_SOCK="${RP_AGENT_DIR}/agent.sock" ssh-add -q -t "${RP_AGENT_KEY_LIFETIME}" - >/dev/null 2>&1; then
        unset RP_AUTOMATION_KEY
        echo "ERROR: ssh-add could not load the automation key (is it an unencrypted private key?)" >&2
        rp_ssh_cleanup
        exit 1
    fi
    unset RP_AUTOMATION_KEY
}

# Append the automation public key to the ssh user's authorized_keys on the VM, once and
# idempotently, through the operator's ssh agent. The caller validates
# RP_AUTOMATION_PUBLIC_KEY to a charset with no quotes, so it is safe inside double quotes.
rp_install_automation_key() {
    local ip="$1"
    rp_legacy_remote_cmd "${ip}" "install -d -m 700 ~/.ssh && { grep -qxF \"${RP_AUTOMATION_PUBLIC_KEY}\" ~/.ssh/authorized_keys 2>/dev/null || printf \"%s\\n\" \"${RP_AUTOMATION_PUBLIC_KEY}\" >> ~/.ssh/authorized_keys; } && chmod 600 ~/.ssh/authorized_keys"
}

if [ -z "${RP_KNOWN_HOSTS:-}" ]; then
    echo "ERROR: no pinned SSH host keys (RP_KNOWN_HOSTS / ssh_known_hosts is empty)." >&2
    echo "       Run 'foundry secrets host-keys --env <env>' and re-apply." >&2
    rp_ssh_cleanup
    exit 1
fi
printf '%s\n' "${RP_KNOWN_HOSTS//;/$'\n'}" >"${RP_KNOWN_HOSTS_FILE}"
if grep -Evq '^[A-Za-z0-9._:,-]+ ssh-ed25519 [A-Za-z0-9+/]+={0,3}$' "${RP_KNOWN_HOSTS_FILE}"; then
    echo "ERROR: the pinned SSH host keys hold a malformed line; run 'foundry secrets host-keys --env <env>'" >&2
    rp_ssh_cleanup
    exit 1
fi

if [ "${RP_AUTOMATION}" -eq 1 ]; then
    rp_start_automation_agent
    # Local ssh, pinned file, private agent. A jumphost is only the ProxyCommand hop: it keeps
    # strict checking on the operator's own known_hosts and agent (ssh does not pass -o options
    # to a -J hop), and nothing is staged there.
    RP_VM_SSH=(
        ssh
        -o StrictHostKeyChecking=yes
        -o "UserKnownHostsFile=${RP_KNOWN_HOSTS_FILE}"
        -o GlobalKnownHostsFile=/dev/null
        -o "IdentityAgent=${RP_AGENT_DIR}/agent.sock"
        -o BatchMode=yes
        -o ConnectTimeout=10
        -o ServerAliveInterval=30
    )
    if [ -n "${JUMPHOST}" ]; then
        RP_VM_SSH+=(-o "ProxyCommand=ssh -o StrictHostKeyChecking=yes -o ConnectTimeout=10 -W %h:%p ${JUMPHOST}")
    fi
    remote_cmd() {
        local ip="$1"
        shift
        "${RP_VM_SSH[@]}" "${RP_SSH_USER}@${ip}" "$*"
    }
    remote_root_cmd() {
        local ip="$1"
        shift
        "${RP_VM_SSH[@]}" "${RP_SSH_USER}@${ip}" "sudo bash -c \"$*\""
    }
else
    rp_stage_known_hosts
    remote_cmd() {
        rp_legacy_remote_cmd "$@"
    }
    remote_root_cmd() {
        rp_legacy_remote_root_cmd "$@"
    }
fi
