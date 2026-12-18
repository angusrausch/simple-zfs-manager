#!/usr/bin/env bash
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
    echo "Run this script as root (for example: sudo ./deploy/cockpit-install.sh)." >&2
    exit 1
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
APP_NAME="zfs-manager"
APP_DIR="/usr/share/cockpit/${APP_NAME}"
CLI_DEST="/usr/bin/zfs-cli"
PYTHON_ENV_DIR="${ROOT_DIR}/.venv"

if [[ -x "${ROOT_DIR}/venv/bin/python3" ]]; then
    PYTHON_ENV_DIR="${ROOT_DIR}/venv"
elif [[ -x "${ROOT_DIR}/.venv/bin/python3" ]]; then
    PYTHON_ENV_DIR="${ROOT_DIR}/.venv"
elif ! python3 -m venv "${PYTHON_ENV_DIR}"; then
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

if [[ ! -f "${ROOT_DIR}/requirements.txt" ]]; then
    echo "Missing Python dependency manifest: ${ROOT_DIR}/requirements.txt" >&2
    exit 1
fi

"${PYTHON_BIN}" -m pip install --disable-pip-version-check --requirement "${ROOT_DIR}/requirements.txt"
"${PYTHON_BIN}" -c 'import pydantic, pydantic_settings'

for binary in zfs zpool; do
    if ! command -v "${binary}" >/dev/null 2>&1; then
        echo "Required ZFS utility '${binary}' is missing; install your distribution's ZFS userland tools." >&2
        exit 1
    fi
done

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
if ! MIGRATION_OUTPUT="$(cd "${ROOT_DIR}" && SZM_APP_ROOT="${ROOT_DIR}" "${PYTHON_BIN}" -m app.core.zfs.sanoid_migration)"; then
    systemctl start sanoid.timer
    exit 1
fi
printf '%s\n' "${MIGRATION_OUTPUT}"

systemctl enable --now sanoid.timer

mkdir -p "${APP_DIR}"
install -m 0644 "${ROOT_DIR}/app/cockpit/${APP_NAME}/manifest.json" "${APP_DIR}/manifest.json"
install -m 0644 "${ROOT_DIR}/app/cockpit/${APP_NAME}/index.html" "${APP_DIR}/index.html"
install -m 0644 "${ROOT_DIR}/app/cockpit/${APP_NAME}/"*.js "${APP_DIR}/"
install -m 0644 "${ROOT_DIR}/app/cockpit/${APP_NAME}/zfs.css" "${APP_DIR}/zfs.css"
install -m 0755 "${ROOT_DIR}/app/cockpit/${APP_NAME}/zfs-cli" "${APP_DIR}/zfs-cli"
rm -f "${APP_DIR}/zfs.js"

printf '#!/usr/bin/env bash\nexport SZM_APP_ROOT=%q\nexec %q %q "$@"\n' \
    "${ROOT_DIR}" "${PYTHON_BIN}" "${APP_DIR}/zfs-cli" > "${CLI_DEST}"
chmod 0755 "${CLI_DEST}"

if command -v systemctl >/dev/null 2>&1; then
    systemctl restart cockpit.socket
fi

echo "Installed Cockpit UI modules and bridge files to ${APP_DIR} and ${CLI_DEST}."
