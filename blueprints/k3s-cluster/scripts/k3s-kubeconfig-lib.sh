#!/bin/bash
# shellcheck shell=bash
# Shared helpers for the k3s-kubeconfig-fetch handlers (#1848). Sourced, never run directly.
#
# The handlers fetch /etc/rancher/k3s/k3s.yaml from the server node when the kubeconfig at
# K3S_KUBECONFIG is missing on this controller, or when K3S_KUBECONFIG_REFRESH is true.
# Nothing here ever prints kubeconfig content.

KC_DEST=""
KC_RAW=""
KC_OUT=""
KC_ERR=""

# kc_warn MESSAGE: append a JSONL warning when the framework gave us a warnings file.
kc_warn() {
    if [ -n "${INFRAFOUNDRY_WARNINGS_FILE:-}" ]; then
        printf '{"source": "k3s-kubeconfig-fetch", "message": "%s"}\n' "$1" >> "${INFRAFOUNDRY_WARNINGS_FILE}"
    fi
}

# kc_cleanup: remove the temporary files. Call it from the EXIT trap.
kc_cleanup() {
    rm -f "${KC_RAW}" "${KC_OUT}" "${KC_ERR}"
}

# kc_refresh_on: true when K3S_KUBECONFIG_REFRESH is true, 1 or yes (any case).
kc_refresh_on() {
    local value="${K3S_KUBECONFIG_REFRESH:-}"
    value=$(printf '%s' "${value}" | tr '[:upper:]' '[:lower:]')
    case "${value}" in
        true | 1 | yes) return 0 ;;
        *) return 1 ;;
    esac
}

# kc_resolve_dest: set KC_DEST from K3S_KUBECONFIG, expanding a leading ~ (no eval). The
# result must be an absolute path without newlines. Returns 1, with a message, otherwise.
kc_resolve_dest() {
    local path="${K3S_KUBECONFIG:-}"
    if [ -z "${path}" ]; then
        echo "ERROR: K3S_KUBECONFIG is not set" >&2
        return 1
    fi
    path="${path/#\~/${HOME}}"
    if [[ "${path}" != /* ]] || [[ "${path}" == *$'\n'* ]]; then
        echo "ERROR: invalid K3S_KUBECONFIG '${K3S_KUBECONFIG}': it must be an absolute path (a leading ~ is expanded)" >&2
        return 1
    fi
    KC_DEST="${path}"
}

# kc_needed: true when the kubeconfig must be fetched (missing, or a refresh is asked for).
kc_needed() {
    if kc_refresh_on; then
        echo "Refresh requested: fetching the kubeconfig to ${KC_DEST}"
        return 0
    fi
    if [ -e "${KC_DEST}" ]; then
        echo "Kubeconfig present at ${KC_DEST}; nothing to fetch"
        return 1
    fi
    echo "Kubeconfig missing at ${KC_DEST}; fetching it from the server node"
    return 0
}

# kc_prepare_temp: create the destination directory and owner-only temporary files beside
# the destination, so the final mv stays on one filesystem.
kc_prepare_temp() {
    local dir
    dir=$(dirname "${KC_DEST}")
    (umask 077; mkdir -p "${dir}")
    KC_RAW=$(umask 077; mktemp "${dir}/.k3s-kubeconfig-raw.XXXXXX")
    KC_OUT=$(umask 077; mktemp "${dir}/.k3s-kubeconfig-new.XXXXXX")
    KC_ERR=$(umask 077; mktemp)
}

# kc_fail NAME ADDR RC: report a failed fetch (stderr, hint, JSONL warning). Never prints
# the fetched content.
kc_fail() {
    local name="$1" addr="$2" rc="$3"
    echo "ERROR: cannot fetch the kubeconfig from ${name} (${addr}) (ssh exit ${rc}); is the node up and reachable from this controller?" >&2
    if [ -s "${KC_ERR}" ]; then
        cat "${KC_ERR}" >&2
    fi
    if [ -s "${KC_ERR}" ] && k3s_host_key_error "${KC_ERR}"; then
        echo "HINT: the pinned SSH host key did not match; run 'foundry secrets host-keys --env <env>' and retry." >&2
    fi
    kc_warn "cannot fetch the kubeconfig from ${name} (ssh exit ${rc}); run a plan or apply again once the node is reachable"
}

# kc_install: check KC_OUT looks like a kubeconfig, then install it at KC_DEST (mode 0600)
# with an atomic mv. Returns 1 and leaves KC_DEST untouched when the content is wrong.
kc_install() {
    if [ ! -s "${KC_OUT}" ] \
        || ! grep -Eq '^[[:space:]]*server:[[:space:]]*https://' "${KC_OUT}" \
        || grep -q '127\.0\.0\.1' "${KC_OUT}"; then
        echo "ERROR: the fetched file does not look like a kubeconfig (empty, no https server, or still pointing at 127.0.0.1); ${KC_DEST} was not changed" >&2
        kc_warn "the fetched file does not look like a kubeconfig; the kubeconfig was not changed"
        return 1
    fi
    chmod 600 "${KC_OUT}"
    mv -f "${KC_OUT}" "${KC_DEST}"
    KC_OUT=""
    echo "Kubeconfig saved to ${KC_DEST} (mode 0600)"
}
