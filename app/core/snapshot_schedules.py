import fcntl
import json
import os
import re
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.core.config import settings
from app.core.system.runner import async_run_command
from app.core.zfs.utils import execute_zfs_command
from app.core.zfs.zfs import create_snapshot, destroy_dataset

SCHEDULE_DIRECTORY = Path("/etc/zfs-manager")
UNIT_DIRECTORY = Path("/etc/systemd/system")
SCHEDULE_FILE = SCHEDULE_DIRECTORY / "snapshot-schedules.json"
SYSTEMCTL = "/usr/bin/systemctl"
CLI_PATH = "/usr/bin/zfs-cli"
CADENCES = frozenset({"hourly", "daily", "weekly", "monthly"})
WEEKDAYS = frozenset({"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"})
_ID = re.compile(r"^[a-f0-9]{32}$")
_TIME = re.compile(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
_DATASET_COMPONENT = re.compile(r"^[A-Za-z0-9_.:-]+$")


def _validate_dataset(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("'dataset_name' must be a non-empty dataset name")
    components = value.split("/")
    if any(
        not _DATASET_COMPONENT.fullmatch(component)
        or component in {".", ".."}
        or component.startswith("-")
        for component in components
    ):
        raise ValueError("'dataset_name' contains an invalid ZFS name")
    return value


def _validate_id(value: Any) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("'id' must be a valid schedule identifier")
    return value


def _validate_record(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Snapshot schedule entries must be objects")
    schedule_id = _validate_id(value.get("id"))
    dataset_name = _validate_dataset(value.get("dataset_name"))
    cadence = value.get("cadence")
    if not isinstance(cadence, str) or cadence not in CADENCES:
        raise ValueError("'cadence' must be hourly, daily, weekly, or monthly")
    time = value.get("time")
    if not isinstance(time, str) or not _TIME.fullmatch(time):
        raise ValueError("'time' must be a valid 24-hour time")
    weekday = value.get("weekday")
    if not isinstance(weekday, str) or weekday not in WEEKDAYS:
        raise ValueError("'weekday' is invalid")
    month_day = value.get("month_day")
    if isinstance(month_day, bool) or not isinstance(month_day, int) or not 1 <= month_day <= 28:
        raise ValueError("'month_day' must be between 1 and 28")
    retention_count = value.get("retention_count")
    if (
        isinstance(retention_count, bool)
        or not isinstance(retention_count, int)
        or not 0 <= retention_count <= 10000
    ):
        raise ValueError("'retention_count' must be between 0 and 10000")
    recursive = value.get("recursive")
    enabled = value.get("enabled")
    if not isinstance(recursive, bool) or not isinstance(enabled, bool):
        raise ValueError("'recursive' and 'enabled' must be booleans")
    return {
        "id": schedule_id,
        "dataset_name": dataset_name,
        "cadence": cadence,
        "time": time,
        "weekday": weekday,
        "month_day": month_day,
        "retention_count": retention_count,
        "recursive": recursive,
        "enabled": enabled,
    }


def _calendar_expression(schedule: dict[str, Any]) -> str:
    if schedule["cadence"] == "hourly":
        return "hourly"
    if schedule["cadence"] == "daily":
        return f"*-*-* {schedule['time']}:00"
    if schedule["cadence"] == "weekly":
        return f"{schedule['weekday']} *-*-* {schedule['time']}:00"
    return f"*-*-{schedule['month_day']:02d} {schedule['time']}:00"


def _unit_name(schedule_id: str) -> str:
    return f"simple-zfs-snapshot-{schedule_id}"


@contextmanager
def _registry_lock() -> Iterator[None]:
    SCHEDULE_DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_path = SCHEDULE_DIRECTORY / ".snapshot-schedules.lock"
    with lock_path.open("a", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _read_registry() -> list[dict[str, Any]]:
    try:
        contents = SCHEDULE_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    try:
        data = json.loads(contents)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Snapshot schedule configuration is invalid JSON") from exc
    if not isinstance(data, list):
        raise RuntimeError("Snapshot schedule configuration must be a list")
    return [_validate_record(record) for record in data]


def _atomic_write(path: Path, contents: str, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_path = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(file_descriptor, mode)
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as temporary_file:
            temporary_file.write(contents)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, path)
    finally:
        if os.path.exists(temporary_path):
            os.unlink(temporary_path)


def _write_registry(schedules: list[dict[str, Any]]) -> None:
    _atomic_write(SCHEDULE_FILE, json.dumps(schedules, indent=2) + "\n", 0o600)


def _write_unit(path: Path, contents: str) -> None:
    _atomic_write(path, contents, 0o644)


def _write_units(schedule: dict[str, Any]) -> None:
    unit_name = _unit_name(schedule["id"])
    service = (
        "[Unit]\n"
        f"Description=Simple ZFS Manager scheduled snapshot {schedule['id']}\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart={CLI_PATH} snapshot.schedule.run {schedule['id']}\n"
    )
    timer = (
        "[Unit]\n"
        f"Description=Timer for Simple ZFS Manager snapshot {schedule['id']}\n\n"
        "[Timer]\n"
        f"OnCalendar={_calendar_expression(schedule)}\n"
        "Persistent=true\n"
        "AccuracySec=1s\n"
        f"Unit={unit_name}.service\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )
    _write_unit(UNIT_DIRECTORY / f"{unit_name}.service", service)
    _write_unit(UNIT_DIRECTORY / f"{unit_name}.timer", timer)


def _remove_units(schedule_id: str) -> None:
    unit_name = _unit_name(schedule_id)
    for extension in ("service", "timer"):
        path = UNIT_DIRECTORY / f"{unit_name}.{extension}"
        try:
            path.unlink()
        except FileNotFoundError:
            pass


async def _systemctl(uid: int, *arguments: str) -> None:
    status, output = await async_run_command(
        uid,
        [SYSTEMCTL, *arguments],
        timeout=30,
    )
    if status != 0:
        detail = output or f"exit status {status}"
        raise RuntimeError(f"systemctl {' '.join(arguments)} failed: {detail}")


async def _reconcile(
    uid: int,
    previous: list[dict[str, Any]],
    updated: list[dict[str, Any]],
) -> None:
    previous_by_id = {schedule["id"]: schedule for schedule in previous}
    updated_by_id = {schedule["id"]: schedule for schedule in updated}
    removed_ids = previous_by_id.keys() - updated_by_id.keys()

    for schedule in updated:
        _write_units(schedule)
    await _systemctl(uid, "daemon-reload")

    for schedule_id in removed_ids:
        old_schedule = previous_by_id[schedule_id]
        if old_schedule["enabled"]:
            await _systemctl(uid, "disable", "--now", f"{_unit_name(schedule_id)}.timer")

    for schedule in updated:
        unit = f"{_unit_name(schedule['id'])}.timer"
        old_schedule = previous_by_id.get(schedule["id"])
        if schedule["enabled"]:
            if old_schedule is None or not old_schedule["enabled"]:
                await _systemctl(uid, "enable", "--now", unit)
            elif old_schedule != schedule:
                await _systemctl(uid, "restart", unit)
        elif old_schedule is not None and old_schedule["enabled"]:
            await _systemctl(uid, "disable", "--now", unit)

    for schedule_id in removed_ids:
        _remove_units(schedule_id)
    if removed_ids:
        await _systemctl(uid, "daemon-reload")


async def _commit(
    uid: int,
    previous: list[dict[str, Any]],
    updated: list[dict[str, Any]],
) -> None:
    _write_registry(updated)
    try:
        await _reconcile(uid, previous, updated)
    except Exception as exc:
        try:
            _write_registry(previous)
            await _reconcile(uid, updated, previous)
        except Exception as rollback_error:
            raise RuntimeError(
                f"{exc}; restoring the previous snapshot schedule state also failed: {rollback_error}"
            ) from exc
        raise


def _find_schedule(schedules: list[dict[str, Any]], schedule_id: str) -> dict[str, Any]:
    for schedule in schedules:
        if schedule["id"] == schedule_id:
            return schedule
    raise FileNotFoundError(f"Snapshot schedule '{schedule_id}' was not found")


async def list_snapshot_schedules(uid: int) -> list[dict[str, Any]]:
    with _registry_lock():
        return _read_registry()


async def create_snapshot_schedule(uid: int, values: dict[str, Any]) -> dict[str, Any]:
    schedule = _validate_record({"id": "0" * 32, "enabled": True, **values})
    await execute_zfs_command(
        uid,
        [settings.ZFS_BINARY, "list", "-H", "-o", "name", schedule["dataset_name"]],
        schedule["dataset_name"],
    )
    with _registry_lock():
        previous = _read_registry()
        schedule["id"] = uuid_hex = uuid.uuid4().hex
        if any(existing["id"] == uuid_hex for existing in previous):
            raise RuntimeError("Generated a duplicate snapshot schedule identifier")
        updated = [*previous, schedule]
        await _commit(uid, previous, updated)
    return schedule


async def update_snapshot_schedule(
    uid: int,
    schedule_id: str,
    values: dict[str, Any],
) -> dict[str, Any]:
    schedule_id = _validate_id(schedule_id)
    updated_schedule = _validate_record({"id": schedule_id, "enabled": True, **values})
    await execute_zfs_command(
        uid,
        [settings.ZFS_BINARY, "list", "-H", "-o", "name", updated_schedule["dataset_name"]],
        updated_schedule["dataset_name"],
    )
    with _registry_lock():
        previous = _read_registry()
        old_schedule = _find_schedule(previous, schedule_id)
        updated_schedule["enabled"] = old_schedule["enabled"]
        updated = [
            updated_schedule if schedule["id"] == schedule_id else schedule
            for schedule in previous
        ]
        await _commit(uid, previous, updated)
    return updated_schedule


async def set_snapshot_schedule_enabled(uid: int, schedule_id: str, enabled: bool) -> dict[str, Any]:
    schedule_id = _validate_id(schedule_id)
    if not isinstance(enabled, bool):
        raise ValueError("'enabled' must be a boolean")
    with _registry_lock():
        previous = _read_registry()
        old_schedule = _find_schedule(previous, schedule_id)
        updated_schedule = {**old_schedule, "enabled": enabled}
        updated = [
            updated_schedule if schedule["id"] == schedule_id else schedule
            for schedule in previous
        ]
        await _commit(uid, previous, updated)
    return updated_schedule


async def delete_snapshot_schedule(uid: int, schedule_id: str) -> None:
    schedule_id = _validate_id(schedule_id)
    with _registry_lock():
        previous = _read_registry()
        _find_schedule(previous, schedule_id)
        updated = [schedule for schedule in previous if schedule["id"] != schedule_id]
        await _commit(uid, previous, updated)


async def run_snapshot_schedule(uid: int, schedule_id: str) -> dict[str, Any]:
    schedule_id = _validate_id(schedule_id)
    with _registry_lock():
        schedule = _find_schedule(_read_registry(), schedule_id)
    if not schedule["enabled"]:
        raise ValueError("Snapshot schedule is disabled")

    prefix = f"szm-{schedule_id}-"
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    snapshot_name = f"{prefix}{timestamp}"
    await create_snapshot(
        uid,
        schedule["dataset_name"],
        snapshot_name,
        recursive=schedule["recursive"],
    )

    pruned: list[str] = []
    if schedule["retention_count"] > 0:
        command = [settings.ZFS_BINARY, "list", "-H", "-t", "snapshot", "-o", "name"]
        if schedule["recursive"]:
            command.append("-r")
        command.append(schedule["dataset_name"])
        output = await execute_zfs_command(uid, command, schedule["dataset_name"])
        grouped: dict[str, list[str]] = {}
        for full_name in output.splitlines():
            dataset, separator, snapshot = full_name.partition("@")
            if separator and snapshot.startswith(prefix):
                grouped.setdefault(dataset, []).append(full_name)
        for names in grouped.values():
            names.sort(key=lambda name: name.partition("@")[2])
            for stale_snapshot in names[:-schedule["retention_count"]]:
                await destroy_dataset(uid, stale_snapshot)
                pruned.append(stale_snapshot)

    return {
        "snapshot": f"{schedule['dataset_name']}@{snapshot_name}",
        "pruned": pruned,
    }
