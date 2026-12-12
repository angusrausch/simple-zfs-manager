import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from app.core import snapshot_schedules


def _schedule(schedule_id="a" * 32, **overrides):
    return {
        "id": schedule_id,
        "dataset_name": "tank/data",
        "cadence": "daily",
        "time": "02:00",
        "weekday": "Mon",
        "month_day": 1,
        "retention_count": 30,
        "recursive": False,
        "enabled": True,
        **overrides,
    }


@pytest.mark.parametrize(
    ("schedule", "expected"),
    [
        (_schedule(cadence="hourly"), "hourly"),
        (_schedule(cadence="daily"), "*-*-* 02:00:00"),
        (_schedule(cadence="weekly", weekday="Sun"), "Sun *-*-* 02:00:00"),
        (_schedule(cadence="monthly", month_day=28), "*-*-28 02:00:00"),
    ],
)
def test_calendar_expression_uses_selected_cadence(schedule, expected):
    assert snapshot_schedules._calendar_expression(schedule) == expected


@pytest.mark.parametrize(
    "schedule",
    [
        _schedule(cadence="every-minute"),
        _schedule(dataset_name="tank/../private"),
        _schedule(month_day=31),
        _schedule(retention_count=-1),
    ],
)
def test_schedule_validation_rejects_invalid_values(schedule):
    with pytest.raises(ValueError):
        snapshot_schedules._validate_record(schedule)


def test_create_schedule_persists_config_and_enables_timer(tmp_path, monkeypatch):
    schedule_directory = tmp_path / "config"
    unit_directory = tmp_path / "systemd"
    monkeypatch.setattr(snapshot_schedules, "SCHEDULE_DIRECTORY", schedule_directory)
    monkeypatch.setattr(snapshot_schedules, "SCHEDULE_FILE", schedule_directory / "schedules.json")
    monkeypatch.setattr(snapshot_schedules, "UNIT_DIRECTORY", unit_directory)
    monkeypatch.setattr(snapshot_schedules, "execute_zfs_command", AsyncMock(return_value="tank/data"))
    systemctl = AsyncMock()
    monkeypatch.setattr(snapshot_schedules, "_systemctl", systemctl)

    created = asyncio.run(
        snapshot_schedules.create_snapshot_schedule(
            0,
            {
                "dataset_name": "tank/data",
                "cadence": "weekly",
                "time": "03:30",
                "weekday": "Sun",
                "month_day": 1,
                "retention_count": 12,
                "recursive": True,
            },
        )
    )

    assert created["enabled"] is True
    assert json.loads((schedule_directory / "schedules.json").read_text()) == [created]
    timer = (unit_directory / f"simple-zfs-snapshot-{created['id']}.timer").read_text()
    assert "OnCalendar=Sun *-*-* 03:30:00" in timer
    assert [call.args[1:] for call in systemctl.await_args_list] == [
        ("daemon-reload",),
        ("enable", "--now", f"simple-zfs-snapshot-{created['id']}.timer"),
    ]


def test_run_schedule_prunes_only_old_owned_snapshots(tmp_path, monkeypatch):
    schedule_id = "a" * 32
    schedule_directory = tmp_path / "config"
    schedule_directory.mkdir()
    monkeypatch.setattr(snapshot_schedules, "SCHEDULE_DIRECTORY", schedule_directory)
    monkeypatch.setattr(snapshot_schedules, "SCHEDULE_FILE", schedule_directory / "schedules.json")
    schedule = _schedule(schedule_id, retention_count=2)
    (schedule_directory / "schedules.json").write_text(json.dumps([schedule]))
    prefix = f"szm-{schedule_id}-"
    existing_snapshots = "\n".join(
        [
            f"tank/data@{prefix}20260101T020000000000Z",
            f"tank/data@{prefix}20260201T020000000000Z",
            f"tank/data@{prefix}20260301T020000000000Z",
            "tank/data@manual",
        ]
    )
    create_snapshot = AsyncMock()
    list_snapshots = AsyncMock(return_value=existing_snapshots)
    destroy_dataset = AsyncMock()
    monkeypatch.setattr(snapshot_schedules, "create_snapshot", create_snapshot)
    monkeypatch.setattr(snapshot_schedules, "execute_zfs_command", list_snapshots)
    monkeypatch.setattr(snapshot_schedules, "destroy_dataset", destroy_dataset)

    result = asyncio.run(snapshot_schedules.run_snapshot_schedule(0, schedule_id))

    create_snapshot.assert_awaited_once()
    destroy_dataset.assert_awaited_once_with(0, f"tank/data@{prefix}20260101T020000000000Z")
    assert result["pruned"] == [f"tank/data@{prefix}20260101T020000000000Z"]
