import asyncio
import json
import re
import shlex
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.zfs.sanoid_config import (
    SANOID_CONFIG,
    _atomic_write,
    _parse_config,
    _validate_with_sanoid,
)
from app.core.system.runner import run_command

LEGACY_DIRECTORY = Path("/etc/zfs-manager")
LEGACY_REGISTRY = LEGACY_DIRECTORY / "snapshot-schedules.json"
LEGACY_UNIT_DIRECTORY = Path("/etc/systemd/system")
SYSTEMCTL = "/usr/bin/systemctl"
_UNIT_NAME = re.compile(r"^simple-zfs-snapshot-([a-f0-9]{32})\.timer$")
_TIME = re.compile(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_CADENCES = ("frequently", "hourly", "daily", "weekly", "monthly", "yearly")


def _read_registry() -> dict[str, dict[str, Any]]:
    try:
        contents = LEGACY_REGISTRY.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    try:
        schedules = json.loads(contents)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Legacy snapshot schedule registry contains invalid JSON") from exc
    if not isinstance(schedules, list):
        raise RuntimeError("Legacy snapshot schedule registry must contain a list")
    result = {}
    for schedule in schedules:
        if not isinstance(schedule, dict):
            raise RuntimeError("Legacy snapshot schedule entries must be objects")
        schedule_id = schedule.get("id")
        if not isinstance(schedule_id, str) or not re.fullmatch(r"[a-f0-9]{32}", schedule_id):
            raise RuntimeError("Legacy snapshot schedule has an invalid ID")
        dataset = schedule.get("dataset_name")
        if not isinstance(dataset, str) or not dataset or any(not part for part in dataset.split("/")):
            raise RuntimeError(f"Legacy schedule {schedule_id} has an invalid dataset")
        cadence = schedule.get("cadence")
        if cadence not in {"hourly", "daily", "weekly", "monthly"}:
            raise RuntimeError(f"Legacy schedule {schedule_id} has an unsupported cadence")
        time = schedule.get("time")
        if not isinstance(time, str) or not _TIME.fullmatch(time):
            raise RuntimeError(f"Legacy schedule {schedule_id} has an invalid time")
        weekday = schedule.get("weekday")
        if weekday not in _WEEKDAYS:
            raise RuntimeError(f"Legacy schedule {schedule_id} has an invalid weekday")
        month_day = schedule.get("month_day")
        if isinstance(month_day, bool) or not isinstance(month_day, int) or not 1 <= month_day <= 28:
            raise RuntimeError(f"Legacy schedule {schedule_id} has an invalid month day")
        retention = schedule.get("retention_count")
        if isinstance(retention, bool) or not isinstance(retention, int) or not 0 <= retention <= 10000:
            raise RuntimeError(f"Legacy schedule {schedule_id} has an invalid retention count")
        if not isinstance(schedule.get("recursive"), bool) or not isinstance(schedule.get("enabled"), bool):
            raise RuntimeError(f"Legacy schedule {schedule_id} has invalid boolean settings")
        result[schedule_id] = schedule
    return result


def _read_timer(timer_path: Path) -> tuple[str, str, bool]:
    match = _UNIT_NAME.fullmatch(timer_path.name)
    if not match:
        raise ValueError(f"Unexpected legacy timer filename: {timer_path.name}")
    schedule_id = match.group(1)
    service_path = timer_path.with_suffix(".service")
    if not service_path.is_file():
        raise RuntimeError(f"Legacy snapshot timer has no service file: {service_path}")

    timer_contents = timer_path.read_text(encoding="utf-8")
    calendar_match = re.search(r"(?m)^OnCalendar=(.+)$", timer_contents)
    if not calendar_match:
        raise RuntimeError(f"Legacy snapshot timer has no OnCalendar entry: {timer_path}")
    service_contents = service_path.read_text(encoding="utf-8")
    command_match = re.search(r"(?m)^ExecStart=(.+)$", service_contents)
    if not command_match:
        raise RuntimeError(f"Legacy snapshot timer has no ExecStart entry: {service_path}")
    try:
        command = shlex.split(command_match.group(1))
    except ValueError as exc:
        raise RuntimeError(f"Invalid ExecStart in {service_path}: {exc}") from exc
    if len(command) < 3 or command[-2:] != ["snapshot.schedule.run", schedule_id]:
        raise RuntimeError(f"Legacy snapshot unit has an unexpected command: {service_path}")
    active, _ = run_command(0, [SYSTEMCTL, "is-active", "--quiet", timer_path.name], timeout=10)
    return schedule_id, calendar_match.group(1).strip(), active == 0


def _parse_calendar(expression: str) -> dict[str, Any]:
    if expression == "hourly":
        return {"cadence": "hourly", "time": "00:00", "weekday": "Mon", "month_day": 1}
    daily = re.fullmatch(r"\*-\*-\* ((?:[01][0-9]|2[0-3])):([0-5][0-9]):00", expression)
    if daily:
        return {
            "cadence": "daily",
            "time": f"{daily.group(1)}:{daily.group(2)}",
            "weekday": "Mon",
            "month_day": 1,
        }
    weekly = re.fullmatch(
        r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \*-\*-\* ((?:[01][0-9]|2[0-3])):([0-5][0-9]):00",
        expression,
    )
    if weekly:
        return {
            "cadence": "weekly",
            "time": f"{weekly.group(2)}:{weekly.group(3)}",
            "weekday": weekly.group(1),
            "month_day": 1,
        }
    monthly = re.fullmatch(
        r"\*-\*-(\d{2}) ((?:[01][0-9]|2[0-3])):([0-5][0-9]):00",
        expression,
    )
    if monthly and 1 <= int(monthly.group(1)) <= 28:
        return {
            "cadence": "monthly",
            "time": f"{monthly.group(2)}:{monthly.group(3)}",
            "weekday": "Mon",
            "month_day": int(monthly.group(1)),
        }
    raise RuntimeError(f"Cannot safely migrate legacy OnCalendar value: {expression}")


def _infer_orphan_schedule(schedule_id: str, expression: str, active: bool) -> dict[str, Any]:
    zfs = shutil.which("zfs") or "/usr/sbin/zfs"
    status, output = run_command(
        0,
        [zfs, "list", "-H", "-t", "snapshot", "-o", "name"],
        timeout=60,
    )
    if status != 0:
        raise RuntimeError(f"Could not inspect legacy snapshots while migrating schedule: {output}")
    prefix = f"@szm-{schedule_id}-"
    datasets = {
        name.partition("@")[0]
        for name in output.splitlines()
        if name.partition("@")[1] and name.partition("@")[2].startswith(prefix.removeprefix("@"))
    }
    if not datasets:
        raise RuntimeError(
            f"Legacy schedule {schedule_id} has no registry or snapshots to infer its dataset; "
            "resolve it before upgrading"
        )
    roots = [
        dataset
        for dataset in datasets
        if not any(other != dataset and dataset.startswith(other + "/") for other in datasets)
    ]
    if len(roots) != 1:
        raise RuntimeError(f"Legacy schedule {schedule_id} spans ambiguous dataset roots")
    root = roots[0]
    return {
        "id": schedule_id,
        "dataset_name": root,
        **_parse_calendar(expression),
        "retention_count": 0,
        "recursive": any(dataset.startswith(root + "/") for dataset in datasets),
        "enabled": active,
    }


def _setting_values(schedule: dict[str, Any]) -> dict[str, Any]:
    cadence = schedule["cadence"]
    time = schedule["time"]
    hour, minute = (int(value) for value in time.split(":"))
    values = {
        "hourly_min": 0,
        "daily_hour": 0,
        "daily_min": 0,
        "weekly_wday": 1,
        "weekly_hour": 0,
        "weekly_min": 0,
        "monthly_mday": 1,
        "monthly_hour": 0,
        "monthly_min": 0,
    }
    if cadence == "daily":
        values.update(daily_hour=hour, daily_min=minute)
    elif cadence == "weekly":
        values.update(
            weekly_wday=(_WEEKDAYS.index(schedule["weekday"]) + 1) % 7,
            weekly_hour=hour,
            weekly_min=minute,
        )
    elif cadence == "monthly":
        values.update(monthly_mday=schedule["month_day"], monthly_hour=hour, monthly_min=minute)
    return values


def _build_dataset_policies(schedules: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    policies: dict[str, dict[str, Any]] = {}
    for schedule in schedules:
        policy = policies.setdefault(
            schedule["dataset_name"],
            {
                "autosnap": False,
                "recursive": False,
                "retention": {cadence: 0 for cadence in _CADENCES},
                "times": {},
            },
        )
        policy["autosnap"] = policy["autosnap"] or schedule["enabled"]
        policy["recursive"] = policy["recursive"] or schedule["recursive"]
        if not schedule["enabled"]:
            continue
        cadence = schedule["cadence"]
        time_settings = _setting_values(schedule)
        if cadence in policy["times"] and policy["times"][cadence] != time_settings:
            raise RuntimeError(
                f"Multiple legacy {cadence} schedules for {schedule['dataset_name']} "
                "have different times and cannot be merged safely"
            )
        policy["times"][cadence] = time_settings
        policy["retention"][cadence] = max(1, schedule["retention_count"])
    return policies


def _append_policies(config_text: str, schedules: list[dict[str, Any]]) -> str:
    if not schedules:
        return config_text
    parser = _parse_config(config_text)
    policies = _build_dataset_policies(schedules)
    conflicts = set(policies).intersection(parser.sections())
    if conflicts:
        raise RuntimeError(
            "Legacy schedules conflict with existing Sanoid dataset sections: "
            + ", ".join(sorted(conflicts))
        )

    lines = [config_text.rstrip(), "", "# Migrated from Simple ZFS Manager systemd schedules."]
    for dataset, policy in sorted(policies.items()):
        lines.extend(
            [
                "",
                f"[{dataset}]",
                f"autosnap = {'yes' if policy['autosnap'] else 'no'}",
                "autoprune = no",
                f"recursive = {'yes' if policy['recursive'] else 'no'}",
            ]
        )
        lines.extend(f"{cadence} = {policy['retention'][cadence]}" for cadence in _CADENCES)
        for cadence, settings in sorted(policy["times"].items()):
            lines.extend(f"{key} = {value}" for key, value in settings.items())
    migrated = "\n".join(lines).lstrip() + "\n"
    _parse_config(migrated)
    return migrated


def migrate_legacy_schedules() -> str:
    registry = _read_registry()
    timer_files = sorted(LEGACY_UNIT_DIRECTORY.glob("simple-zfs-snapshot-*.timer"))
    units = [_read_timer(path) for path in timer_files]
    schedules = list(registry.values())
    for schedule_id, expression, active in units:
        if schedule_id not in registry:
            schedules.append(_infer_orphan_schedule(schedule_id, expression, active))
    if not schedules and not timer_files:
        return "No legacy snapshot schedules found."

    try:
        previous_config = SANOID_CONFIG.read_text(encoding="utf-8")
    except FileNotFoundError:
        previous_config = ""
    migrated_config = _append_policies(previous_config, schedules)
    _parse_config(migrated_config)
    asyncio.run(_validate_with_sanoid(0, migrated_config))

    active_ids = {schedule_id for schedule_id, _, active in units if active}
    active_units = [
        path.name
        for path in timer_files
        if _UNIT_NAME.fullmatch(path.name).group(1) in active_ids
    ]
    try:
        for path in timer_files:
            status, output = run_command(
                0,
                [SYSTEMCTL, "disable", "--now", path.name],
                timeout=30,
            )
            if status != 0:
                raise RuntimeError(f"Could not disable legacy timer {path.name}: {output}")
        _atomic_write(SANOID_CONFIG, migrated_config)
    except Exception:
        for unit in active_units:
            run_command(0, [SYSTEMCTL, "enable", "--now", unit], timeout=30)
        raise

    if LEGACY_REGISTRY.exists():
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        archive = LEGACY_REGISTRY.with_name(f"{LEGACY_REGISTRY.name}.migrated-{timestamp}")
        suffix = 1
        while archive.exists():
            archive = LEGACY_REGISTRY.with_name(
                f"{LEGACY_REGISTRY.name}.migrated-{timestamp}-{suffix}"
            )
            suffix += 1
        LEGACY_REGISTRY.replace(archive)

    for timer_path in timer_files:
        schedule_id = _UNIT_NAME.fullmatch(timer_path.name).group(1)
        for extension in ("timer", "service"):
            (LEGACY_UNIT_DIRECTORY / f"simple-zfs-snapshot-{schedule_id}.{extension}").unlink(missing_ok=True)
    status, output = run_command(0, [SYSTEMCTL, "daemon-reload"], timeout=30)
    if status != 0:
        raise RuntimeError(f"Could not reload systemd after migrating schedules: {output}")
    return f"Migrated {len(schedules)} legacy snapshot schedule(s) to Sanoid."


if __name__ == "__main__":
    print(migrate_legacy_schedules())
