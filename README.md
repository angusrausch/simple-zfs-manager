# Simple ZFS Manager

A lightweight, no-database NAS management tool designed for ARM-based hardware and minimal overhead.

I wanted to move my NAS setup to a Raspberry Pi, but TrueNAS does not support the platform natively. Simple ZFS Manager is my solution: a straightforward web interface for managing ZFS datasets, snapshots, and network shares without the bloat of a full operating system distribution.

---

## Design Philosophy

The project is built around being unopinionated and lightweight, serving as a clean management layer rather than a restrictive ecosystem.

*   **No Database:** System state is determined directly from the underlying OS configuration. This avoids sync issues and prevents data corruption caused by a broken software state.
*   **System-Native Auth:** The standalone web app uses Linux PAM authentication. When hosted in Cockpit, Cockpit handles PAM authentication and privileged authorization.
*   **Direct File Modification:** Configuration changes (such as Samba or NFS exports) are written directly to system files safely and predictably.
*   **Target Audience:** Users running low-compute or ARM-based hardware (like the Raspberry Pi), or home lab hobbyists who want a simple web UI over ZFS without handing total control of their Linux installation over to OpenMediaVault or TrueNAS.

### Tech Stack
*   **Backend:** Python 3 with FastAPI
*   **Frontend:** Plain JavaScript, HTML, and CSS
*   **Authentication:** Cockpit session and polkit for Cockpit operations; PAM-backed sessions for standalone web use

---

## Cockpit Integration

The Cockpit package manifest is in `app/cockpit/zfs-manager/manifest.json`. It requires Cockpit 330 or newer, matching the configuration on `devnas` (Cockpit 360). Cockpit authenticates users; the package does not request or store their passwords. Privileged operations are called through Cockpit's `cockpit.spawn` bridge with `superuser: "require"`.

The Cockpit-specific page in `app/cockpit/zfs-manager/` is split into shared bridge/form helpers and focused pool, dataset, snapshot, disk, and Sanoid modules; the standalone templates and login page are unchanged. Run `sudo ./deploy/cockpit-install.sh` to install the UI, manifest, and launcher and refresh `cockpit.socket`. The installer creates or reuses a project virtual environment, installs `requirements.txt`, installs Sanoid when needed, migrates any existing Simple ZFS Manager schedules, enables `sanoid.timer`, and points `SZM_APP_ROOT` at this checkout. The bridge requires the system ZFS utilities (`zfs` and `zpool`) to be installed. It exposes the operations implemented in `app/core/zfs/zfs.py` and `app/core/zfs/zpool.py`, including pool and dataset lifecycle, snapshots, encryption-key operations, and replication.

Snapshot policies use Sanoid's native configuration format at `/etc/sanoid/sanoid.conf`. Cockpit presents dataset policies and reusable templates as editable cards with grouped controls rather than a raw configuration textbox. The editor covers Sanoid's retention classes (`frequently`, `hourly`, `daily`, `weekly`, `monthly`, and `yearly`), scheduling, templates, recursion controls, hooks, and monitoring options. Existing legacy schedules are migrated with pruning disabled so existing snapshots are preserved; review and adjust their retention policies in the editor. Saving checks the configuration against the installed Sanoid defaults and runs Sanoid in read-only mode before atomically writing it; snapshots and pruning are not performed during validation. Sanoid's systemd timer applies the policy on its normal schedule. Secret key values are sent over standard input, not process arguments. Unknown bridge actions are rejected.

The Cockpit page is a separate frontend from the standalone templates in `app/templates/`.

---

## Technical Scope

The tool interacts directly with standard Linux CLI utilities to expose a web-based management layer for:

*   **ZFS Lifecycle:** Dataset creation, deletion, capacity tracking, and tuning properties.
*   **Data Protection:** Automated snapshotting schedules and dataset replication tasks.
*   **Network Storage:** Generating and managing SMB (Samba) and NFS shares natively.

---

## Roadmap

- [ ] Initialize Flask application boilerplate
- [ ] Implement PAM authentication and session handling for the login page
- [ ] Integrate core ZFS dataset parsing and creation controls
- [ ] Implement ZFS snapshot management and replication triggers
- [ ] Integrate SMB share parsing and file generation
- [ ] Integrate NFS share parsing and export configuration
- [ ] Harden security model (mitigate raw root-privilege execution)

---

## Contributing

This is a personal, spare-time project. If you are interested in the design concepts, want to test it on your own ARM hardware, or want to suggest architecture improvements, please open an Issue or start a Discussion thread.
