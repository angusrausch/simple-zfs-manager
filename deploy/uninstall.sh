#!/usr/bin/env bash
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
    echo "Run this script as root (for example: sudo $0)." >&2
    exit 1
fi

APP_NAME="zfs-manager"
APP_DIR="/usr/share/cockpit/${APP_NAME}"
PYTHON_DEST_DIR="/opt/${APP_NAME}"
CLI_DEST="/usr/bin/zfs-cli"

while true; do
    echo "This will uninstall Simple ZFS Manager from Cockpit."
    read -r -p "Do you want to proceed? [y/n] " response
    case "$response" in
        [yY][eE][sS]|[yY]) 
            echo "Continuing..."
            break
            ;;
        [nN][oO]|[nN])
            echo "Cancelled."
            exit 0
            ;;
        *)
            echo "Please answer yes or no."
            ;;
    esac
done

rm -rf "${APP_DIR}" >&2
rm -f "${CLI_DEST}" >&2
rm -rf "${PYTHON_DEST_DIR}" 


echo "Uninstalled Simple ZFS Manager, restarting Cockpit to apply changes"
systemctl restart cockpit.socket
echo "Successfully Uninstalled Simple ZFS Manager"
