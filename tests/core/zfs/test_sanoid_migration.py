import json
from unittest.mock import AsyncMock

import pytest

from app.core.zfs import sanoid_config, sanoid_migration


DEFAULTS = """\
[template_default]
autosnap = yes
autoprune = yes
frequently = 0
hourly = 48
daily = 90
weekly = 8
monthly = 12
yearly = 2
recursive = yes
hourly_min = 0
daily_hour = 0
daily_min = 0
weekly_wday = 1
weekly_hour = 0
weekly_min = 0
monthly_mday = 1
monthly_hour = 0
monthly_min = 0
use_template =
"""


def _configure_paths(tmp_path, monkeypatch):
    defaults = tmp_path / "sanoid.defaults.conf"
    defaults.write_text(DEFAULTS, encoding="utf-8")
    config = tmp_path / "sanoid.conf"
    registry_dir = tmp_path / "legacy"
    units = tmp_path / "systemd"
    registry_dir.mkdir()
    units.mkdir()
    monkeypatch.setattr(sanoid_config, "SANOID_DEFAULTS", defaults)
    monkeypatch.setattr(sanoid_migration, "SANOID_CONFIG", config)
    monkeypatch.setattr(sanoid_migration, "LEGACY_DIRECTORY", registry_dir)
    monkeypatch.setattr(sanoid_migration, "LEGACY_REGISTRY", registry_dir / "snapshot-schedules.json")
    monkeypatch.setattr(sanoid_migration, "LEGACY_UNIT_DIRECTORY", units)
    return config, registry_dir / "snapshot-schedules.json", units


def test_legacy_calendar_values_map_to_sanoid_cadence_options():
    assert sanoid_migration._parse_calendar("hourly")["cadence"] == "hourly"
    assert sanoid_migration._parse_calendar("*-*-* 02:15:00") == {
        "cadence": "daily",
        "time": "02:15",
        "weekday": "Mon",
        "month_day": 1,
    }
    assert sanoid_migration._parse_calendar("Sun *-*-* 03:30:00")["weekday"] == "Sun"
    with pytest.raises(RuntimeError, match="Cannot safely migrate"):
        sanoid_migration._parse_calendar("*-*-31 02:00:00")


def test_migration_preserves_recursive_hourly_policy_without_pruning(tmp_path, monkeypatch):
    config, registry, units = _configure_paths(tmp_path, monkeypatch)
    schedule_id = "a" * 32
    registry.write_text(json.dumps([{
        "id": schedule_id,
        "dataset_name": "tank/data",
        "cadence": "hourly",
        "time": "02:00",
        "weekday": "Mon",
        "month_day": 1,
        "retention_count": 0,
        "recursive": True,
        "enabled": True,
    }]), encoding="utf-8")
    timer = units / f"simple-zfs-snapshot-{schedule_id}.timer"
    timer.write_text("[Timer]\nOnCalendar=hourly\n", encoding="utf-8")
    service = units / f"simple-zfs-snapshot-{schedule_id}.service"
    service.write_text(
        f"[Service]\nExecStart=/usr/bin/zfs-cli snapshot.schedule.run {schedule_id}\n",
        encoding="utf-8",
    )
    commands = []

    def run_command(uid, command, timeout=20):
        commands.append(command)
        return 0, ""

    monkeypatch.setattr(sanoid_migration, "run_command", run_command)
    monkeypatch.setattr(sanoid_migration, "_read_timer", lambda _: (schedule_id, "hourly", True))
    monkeypatch.setattr(sanoid_migration, "_validate_with_sanoid", AsyncMock())

    result = sanoid_migration.migrate_legacy_schedules()

    saved = config.read_text(encoding="utf-8")
    assert result == "Migrated 1 legacy snapshot schedule(s) to Sanoid."
    assert "[tank/data]" in saved
    assert "autosnap = yes" in saved
    assert "autoprune = no" in saved
    assert "recursive = yes" in saved
    assert "hourly = 1" in saved
    assert timer.exists() is False
    assert service.exists() is False
    assert registry.exists() is False
    assert list(registry.parent.glob("snapshot-schedules.json.migrated-*"))
    assert any(command[:3] == [sanoid_migration.SYSTEMCTL, "disable", "--now"] for command in commands)
    assert commands[-1] == [sanoid_migration.SYSTEMCTL, "daemon-reload"]


def test_orphaned_schedule_infers_dataset_and_recursion(tmp_path, monkeypatch):
    monkeypatch.setattr(sanoid_migration.shutil, "which", lambda binary: "/sbin/zfs")
    monkeypatch.setattr(
        sanoid_migration,
        "run_command",
        lambda uid, command, timeout=20: (
            0,
            "tank/data@szm-a" + "a" * 31 + "-20260101T000000000000Z\n"
            "tank/data/child@szm-a" + "a" * 31 + "-20260101T000000000000Z",
        ),
    )
    result = sanoid_migration._infer_orphan_schedule("a" * 32, "hourly", True)
    assert result["dataset_name"] == "tank/data"
    assert result["recursive"] is True
    assert result["retention_count"] == 0


def test_migration_refuses_to_overwrite_existing_sanoid_dataset_policy(tmp_path, monkeypatch):
    config, registry, _ = _configure_paths(tmp_path, monkeypatch)
    registry.write_text(json.dumps([{
        "id": "b" * 32,
        "dataset_name": "tank/data",
        "cadence": "daily",
        "time": "02:00",
        "weekday": "Mon",
        "month_day": 1,
        "retention_count": 5,
        "recursive": False,
        "enabled": True,
    }]), encoding="utf-8")
    config.write_text("[tank/data]\nautosnap = yes\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="conflict with existing Sanoid"):
        sanoid_migration.migrate_legacy_schedules()
