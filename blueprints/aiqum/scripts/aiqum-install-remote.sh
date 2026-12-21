#!/bin/bash
# AIQUM RPM install script — runs on the target AIQUM VM
#
# This is **not** a framework event-handler script and does **not** follow the
# jumphost portability contract used by `aiqum-post-terraform.sh`. It is
# specifically Rocky 9 RPM-family tooling and is uploaded + executed on the
# provisioned AIQUM VM itself.
#
# Runs on:
#   The AIQUM Rocky 9 Proxmox VM (cloned from the `rocky9-template` blueprint).
#   NOT the jumphost, NOT the InfraFoundry orchestration host.
#
# Invoked by:
#   `aiqum-post-terraform.sh` via `remote_upload` (scp) + `remote_cmd_long`
#   (ssh) in Phase 2 of the post-deploy flow. The caller runs as the
#   non-root `ansible` user; this script uses `sudo` for privileged steps.
#
# Environment variables:
#   AIQUM_URL_BASE  Base URL hosting the AIQUM RPM and sibling install scripts
#                   (default: a placeholder that fails the download):
#                     - netapp-um-9.18-el9.x86_64.rpm (~1.9 GB)
#                     - pre_install_check.sh
#                     - install7zip.sh
#                   http is allowed: the SHA-256 values below cover the content.
#   AIQUM_RPM_SHA256                Required. SHA-256 of the RPM.
#   AIQUM_PRE_INSTALL_CHECK_SHA256  Required. SHA-256 of pre_install_check.sh.
#   AIQUM_INSTALL7ZIP_SHA256        Required. SHA-256 of install7zip.sh.
#   AIQUM_CONTINUE_ON_PRE_INSTALL_FAILURE
#                   Optional. "true": a failed pre_install_check.sh is reported
#                   and the installation goes on. Default: it stops here.
#   AIQUM_WORK_DIR  Optional. Download directory (default /tmp/aiqum-install).
#
# Each file downloaded from AIQUM_URL_BASE is written to a temporary name,
# checked against its SHA-256 and renamed only on a match; nothing is run or
# installed before that. A mismatch (or an HTTP error) deletes the partial file
# and fetches it once more, then the step fails. The EPEL and MySQL repository
# packages come over https; no checksum is published for them in a form checked
# here.
#
# Target OS tool assumptions (all present in the Rocky 9 base install
# unless noted):
#   - bash 4+
#   - sudo
#   - yum (RPM package manager)
#   - curl, sha256sum
#   - systemctl (systemd)
#   - firewall-cmd (installed by step 5 if absent — firewalld is not in the
#     minimal Rocky 9 base)
#   - rpm
#   - awk, ls (coreutils)
#   `wget` is NOT assumed — step 1 installs it (the vendor scripts may use it).
#
# Side effects (on the target VM):
#   - Installs `wget` + `unzip`
#   - Configures the EPEL and MySQL 8.4 Community yum repositories
#   - Installs 7-Zip (via the hosted `install7zip.sh`)
#   - Installs and enables `firewalld`; opens AIQUM ports
#     (80, 443, 8080, 9443, 56072, 56080, 56443)
#   - Downloads the AIQUM RPM (~1.9 GB) to `/tmp/aiqum-install/`
#   - Runs `pre_install_check.sh`
#   - Installs the `netapp-um-9.18-el9.x86_64.rpm` + ~225 dependencies
set -euo pipefail

log() { echo "[$(date +%H:%M:%S)] $*"; }

AIQUM_URL_BASE="${AIQUM_URL_BASE:-http://your-web-server/applications/aiqum}"
AIQUM_URL_BASE="${AIQUM_URL_BASE%/}"
: "${AIQUM_RPM_SHA256:?required}"
: "${AIQUM_PRE_INSTALL_CHECK_SHA256:?required}"
: "${AIQUM_INSTALL7ZIP_SHA256:?required}"
AIQUM_CONTINUE_ON_PRE_INSTALL_FAILURE="${AIQUM_CONTINUE_ON_PRE_INSTALL_FAILURE:-false}"
AIQUM_WORK_DIR="${AIQUM_WORK_DIR:-/tmp/aiqum-install}"

RPM_NAME="netapp-um-9.18-el9.x86_64.rpm"
EPEL_URL="https://dl.fedoraproject.org/pub/epel/epel-release-latest-9.noarch.rpm"
MYSQL_REPO_URL="https://repo.mysql.com/yum/mysql-8.4-community/el/9/x86_64/mysql84-community-release-el9-1.noarch.rpm"

for name in AIQUM_RPM_SHA256 AIQUM_PRE_INSTALL_CHECK_SHA256 AIQUM_INSTALL7ZIP_SHA256; do
    if ! [[ "${!name}" =~ ^[0-9a-fA-F]{64}$ ]]; then
        echo "ERROR: ${name} must be a 64-character hex SHA-256" >&2
        exit 1
    fi
done
if ! [[ "${AIQUM_URL_BASE}" =~ ^https?://[A-Za-z0-9._~:/@%+-]+$ ]]; then
    echo "ERROR: AIQUM_URL_BASE must be an http(s) URL without spaces or quotes" >&2
    exit 1
fi
case "${AIQUM_CONTINUE_ON_PRE_INSTALL_FAILURE}" in
    true | True | false | False) ;;
    *)
        echo "ERROR: AIQUM_CONTINUE_ON_PRE_INSTALL_FAILURE must be true or false" >&2
        exit 1
        ;;
esac

mkdir -p "${AIQUM_WORK_DIR}"
cd "${AIQUM_WORK_DIR}"

# True when FILE's SHA-256 equals EXPECTED (hex, either case).
sha256_matches() {
    local file="$1" expected="${2,,}"
    echo "${expected}  ${file}" | sha256sum -c --status -
}

# Download URL to DEST and check it against EXPECTED; fail with a message otherwise.
#   - A complete file already at DEST that matches is used again.
#   - The download goes to DEST.part and is renamed only after the checksum matched, so an
#     interrupted download is never taken as complete.
#   - An HTTP error (curl -f) or a mismatch deletes the partial file and tries once more.
fetch_verified() {
    local url="$1" dest="$2" expected="$3" attempt
    if [ -f "${dest}" ]; then
        if sha256_matches "${dest}" "${expected}"; then
            echo "  ${dest} already downloaded and verified ($(ls -lh "${dest}" | awk '{print $5}'))"
            return 0
        fi
        echo "  ${dest} does not match the expected SHA-256; deleting it"
        rm -f "${dest}"
    fi
    for attempt in 1 2; do
        rm -f "${dest}.part"
        echo "  Downloading ${url} (attempt ${attempt} of 2)"
        if curl -4 -fsS -o "${dest}.part" "${url}" && sha256_matches "${dest}.part" "${expected}"; then
            mv -f "${dest}.part" "${dest}"
            echo "  ${dest} verified ($(ls -lh "${dest}" | awk '{print $5}'))"
            return 0
        fi
        echo "  ${dest}: download failed or SHA-256 mismatch" >&2
        rm -f "${dest}.part"
    done
    echo "ERROR: could not download ${dest} from ${url} with the expected SHA-256; not using it" >&2
    return 1
}

# Download a repository package over https to DEST. The file is renamed only after curl
# reported success, so a failed or interrupted download is never installed.
fetch_https() {
    local url="$1" dest="$2"
    rm -f "${dest}.part"
    if ! curl -4 -fsS -o "${dest}.part" "${url}"; then
        rm -f "${dest}.part"
        echo "ERROR: could not download ${url}" >&2
        return 1
    fi
    mv -f "${dest}.part" "${dest}"
}

# --- Step 1: Install basic tools ---
log "=== Step 1: Installing basic tools ==="
sudo yum install -y wget unzip

# --- Step 2: Configure EPEL repository ---
echo ""
log "=== Step 2: Configuring EPEL repository ==="
fetch_https "${EPEL_URL}" epel-release-latest-9.noarch.rpm
sudo yum install -y ./epel-release-latest-9.noarch.rpm

# --- Step 3: Configure MySQL 8.4 Community repository ---
echo ""
log "=== Step 3: Configuring MySQL 8.4 Community repository ==="
fetch_https "${MYSQL_REPO_URL}" mysql84-community-release-el9-1.noarch.rpm
sudo yum install -y ./mysql84-community-release-el9-1.noarch.rpm

# --- Step 4: Install 7-Zip ---
echo ""
log "=== Step 4: Installing 7-Zip ==="
fetch_verified "${AIQUM_URL_BASE}/install7zip.sh" install7zip.sh "${AIQUM_INSTALL7ZIP_SHA256}"
chmod +x install7zip.sh
sudo bash install7zip.sh

# --- Step 5: Install firewalld and open AIQUM ports ---
echo ""
log "=== Step 5: Configuring firewall ==="
sudo yum install -y firewalld
sudo systemctl enable firewalld
sudo systemctl start firewalld
# AIQUM requires: 443 (web/API), 9443 (cluster agent AMQP), 80, 8080, 56072, 56080, 56443
sudo firewall-cmd --permanent \
    --add-port=80/tcp --add-port=443/tcp --add-port=9443/tcp \
    --add-port=8080/tcp --add-port=56072/tcp --add-port=56080/tcp --add-port=56443/tcp
sudo firewall-cmd --reload

# --- Step 6: Download AIQUM files ---
echo ""
log "=== Step 6: Downloading AIQUM files ==="
fetch_verified "${AIQUM_URL_BASE}/pre_install_check.sh" pre_install_check.sh "${AIQUM_PRE_INSTALL_CHECK_SHA256}"
chmod +x pre_install_check.sh
echo "Fetching the netapp-um RPM (~1.9GB, please wait)..."
fetch_verified "${AIQUM_URL_BASE}/${RPM_NAME}" "${RPM_NAME}" "${AIQUM_RPM_SHA256}"

# --- Step 7: Verify prerequisites ---
echo ""
log "=== Step 7: Verifying prerequisites ==="
if ! sudo bash pre_install_check.sh; then
    if [ "${AIQUM_CONTINUE_ON_PRE_INSTALL_FAILURE,,}" = "true" ]; then
        echo "WARNING: pre_install_check.sh failed; continuing because aiqum_continue_on_pre_install_failure is true" >&2
    else
        echo "ERROR: pre_install_check.sh failed; fix what it reports, or set" >&2
        echo "       aiqum_continue_on_pre_install_failure: true to install anyway" >&2
        exit 1
    fi
fi

# --- Step 8: Install AIQUM RPM ---
echo ""
log "=== Step 8: Installing AIQUM RPM ==="
echo "This may take several minutes..."
sudo yum install -y "./${RPM_NAME}"

echo ""
echo "AIQUM_INSTALL_COMPLETE"
