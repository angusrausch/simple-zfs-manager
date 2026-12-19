#!/usr/bin/env bash
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
    echo "Run this script as root (for example: sudo $0)." >&2
    exit 1
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
APP_NAME="zfs-manager"
APP_DIR="/usr/share/cockpit/${APP_NAME}"
CLI_DEST="/usr/bin/zfs-cli"
PYTHON_DEST_DIR="/opt/${APP_NAME}"
PYTHON_ENV_DIR="${PYTHON_DEST_DIR}/.venv"


# Set python directory

mkdir -p "${PYTHON_DEST_DIR}"
cp -rf "${ROOT_DIR}/app" "${ROOT_DIR}/pyproject.toml" "${ROOT_DIR}/requirements.txt" "${ROOT_DIR}/deploy" "${PYTHON_DEST_DIR}"
if [[ -f "${ROOT_DIR}/.env" ]]; then
    cp -f "${ROOT_DIR}/.env" "${PYTHON_DEST_DIR}"
fi

if ! python3 -m venv "${PYTHON_ENV_DIR}"; then
    if ! command -v apt-get >/dev/null 2>&1; then
        echo "Python virtual-environment support is required (python3-venv)." >&2
        exit 1
    fi
    apt-get update
    apt-get install -y python3-venv
    python3 -m venv "${PYTHON_ENV_DIR}"
fi

PYTHON_BIN="${PYTHON_ENV_DIR}/bin/python3"
if ! "${PYTHON_BIN}" -m pip --version >/dev/null 2>&1; then
    "${PYTHON_BIN}" -m ensurepip --upgrade
fi

if [[ ! -f "${PYTHON_DEST_DIR}/requirements.txt" ]]; then
    echo "Missing Python dependency manifest: ${PYTHON_DEST_DIR}/requirements.txt" >&2
    exit 1
fi

"${PYTHON_BIN}" -m pip install --disable-pip-version-check --requirement "${PYTHON_DEST_DIR}/requirements.txt"
"${PYTHON_BIN}" -c 'import pydantic, pydantic_settings'


# Check ZFS is setup
for binary in zfs zpool; do
    if ! command -v "${binary}" >/dev/null 2>&1; then
        echo "Required ZFS utility '${binary}' is missing; install your distribution's ZFS userland tools." >&2
        exit 1
    fi
done

# Check sanoid setup
if ! command -v sanoid >/dev/null 2>&1; then
    if ! command -v apt-get >/dev/null 2>&1; then
        echo "Sanoid is required for snapshot policies; install it with your distribution's package manager." >&2
        exit 1
    fi
    apt-get update
    apt-get install -y sanoid
fi

if [[ ! -f /usr/share/sanoid/sanoid.defaults.conf ]]; then
    echo "Sanoid is installed, but /usr/share/sanoid/sanoid.defaults.conf is missing." >&2
    exit 1
fi
if ! command -v systemctl >/dev/null 2>&1; then
    echo "systemctl is required to enable Sanoid's timer." >&2
    exit 1
fi
install -d -m 0755 /etc/sanoid
if [[ ! -e /etc/sanoid/sanoid.conf ]]; then
    install -m 0644 /dev/null /etc/sanoid/sanoid.conf
fi

systemctl stop sanoid.timer
if ! MIGRATION_OUTPUT="$(cd "${PYTHON_DEST_DIR}" && "${PYTHON_BIN}" -m app.core.zfs.sanoid_migration)"; then
    systemctl start sanoid.timer
    exit 1
fi
printf '%s\n' "${MIGRATION_OUTPUT}"

systemctl enable --now sanoid.timer

# Setup cockpit requirements
mkdir -p "${APP_DIR}"
install -m 0644 "${PYTHON_DEST_DIR}/app/cockpit/${APP_NAME}/manifest.json" "${APP_DIR}/manifest.json"
install -m 0644 "${PYTHON_DEST_DIR}/app/cockpit/${APP_NAME}/index.html" "${APP_DIR}/index.html"
install -m 0644 "${PYTHON_DEST_DIR}/app/cockpit/${APP_NAME}/"*.js "${APP_DIR}/"
install -m 0644 "${PYTHON_DEST_DIR}/app/cockpit/${APP_NAME}/zfs.css" "${APP_DIR}/zfs.css"
install -m 0755 "${PYTHON_DEST_DIR}/app/cockpit/${APP_NAME}/zfs-cli" "${APP_DIR}/zfs-cli"
rm -f "${APP_DIR}/zfs.js"

printf '#!/usr/bin/env bash\nexport SZM_APP_ROOT=%q\nexec %q %q "$@"\n' \
    "${PYTHON_DEST_DIR}" "${PYTHON_BIN}" "${APP_DIR}/zfs-cli" > "${CLI_DEST}"
chmod 0755 "${CLI_DEST}"

if command -v systemctl >/dev/null 2>&1; then
    systemctl restart cockpit.socket
fi

echo "Installed Cockpit UI modules and bridge files to ${APP_DIR} and ${CLI_DEST}."
