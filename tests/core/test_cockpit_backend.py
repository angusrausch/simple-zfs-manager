import io
import json
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.cockpit_backend import dispatch, main
from app.core.zfs.models import ImportablePool, PoolState, RaidType


def test_dispatch_pool_status_serializes_models():
    pool = PoolState(name="tank", health="ONLINE", size=100, allocated=25, free=75)

    with patch("app.core.cockpit_backend.get_pool_status", new=AsyncMock(return_value=[pool])) as status:
        response = dispatch("pool.status", {})

    assert response == {
        "ok": True,
        "result": [
            {
                "name": "tank",
                "health": "ONLINE",
                "size": 100,
                "allocated": 25,
                "free": 75,
                "read_errors": 0,
                "write_errors": 0,
                "checksum_errors": 0,
                "vdev_tree": None,
            }
        ],
    }
    status.assert_awaited_once_with(os.getuid(), None)


def test_dispatch_pool_importable_preserves_large_ids_for_javascript():
    pool_id = 18085005307675234832
    pool = ImportablePool(name="tank", id=pool_id, healthy=True)

    with patch(
        "app.core.cockpit_backend.get_importable_pools",
        new=AsyncMock(return_value=[pool]),
    ):
        response = dispatch("pool.importable", {})

    assert response == {
        "ok": True,
        "result": [{"name": "tank", "id": str(pool_id), "healthy": True}],
    }


def test_dispatch_pool_import_accepts_exact_decimal_id_string():
    pool_id = 18085005307675234832
    with patch(
        "app.core.cockpit_backend.import_pool",
        new=AsyncMock(return_value=None),
    ) as import_pool:
        response = dispatch("pool.import", {"id": str(pool_id)})

    assert response == {"ok": True, "result": None}
    import_pool.assert_awaited_once_with(os.getuid(), pool_id, None)


def test_dispatch_dataset_list_passes_details_option():
    with patch("app.core.cockpit_backend.get_dataset", new=AsyncMock(return_value=[])) as datasets:
        response = dispatch("dataset.list", {"detailed": True})

    assert response == {"ok": True, "result": []}
    datasets.assert_awaited_once_with(
        os.getuid(),
        dataset_name=None,
        child_datasets=False,
        snapshot=False,
        detailed=True,
    )


def test_dispatch_rejects_unknown_actions_and_invalid_parameters():
    assert dispatch("system.command", {}) == {
        "ok": False,
        "problem": "unknown-action",
        "message": "Unknown action: system.command",
    }
    assert dispatch("dataset.list", {"detailed": "yes"}) == {
        "ok": False,
        "problem": "invalid-input",
        "message": "'detailed' must be a boolean",
    }


@pytest.mark.parametrize(
    ("action", "handler_name", "params", "expected_args", "expected_kwargs", "is_async"),
    [
        ("pool.list", "list_pool", {}, (None,), {}, True),
        ("pool.importable", "get_importable_pools", {}, (), {}, True),
        ("pool.import", "import_pool", {"id": 7, "custom_name": ""}, (7, None), {}, True),
        ("pool.export", "export_pool", {"name": "tank", "force": True}, ("tank",), {"force": True}, True),
        (
            "pool.create",
            "create_pool",
            {"name": "tank", "disks": ["/dev/sda"], "raid_type": "mirror", "force": True},
            ("tank", ["/dev/sda"], RaidType.MIRROR),
            {"force": True},
            True,
        ),
        (
            "pool.create",
            "create_pool",
            {"name": "tank", "disks": ["/dev/sda"], "raid_type": "stripe"},
            ("tank", ["/dev/sda"], RaidType.STRIPE),
            {"force": False},
            True,
        ),
        ("pool.destroy", "destroy_pool", {"name": "tank"}, ("tank",), {"force": False}, True),
        ("pool.scrub", "scrub_pool", {"name": "tank"}, ("tank",), {}, True),
        ("pool.used_disks", "get_used_disks", {}, (), {}, True),
        (
            "dataset.create",
            "create_dataset",
            {"parent": "tank", "dataset_name": "child", "create_parents": True, "encryption_key": "secret"},
            ("tank", "child"),
            {"create_parents": True, "encryption_key": "secret"},
            True,
        ),
        (
            "dataset.destroy",
            "destroy_dataset",
            {"dataset_name": "tank/child", "recursive": True},
            ("tank/child",),
            {"recursive": True},
            True,
        ),
        (
            "dataset.rename",
            "rename_dataset",
            {"old_name": "tank/old", "new_name": "tank/new", "create_parents": True},
            ("tank/old", "tank/new"),
            {"create_parents": True},
            True,
        ),
        (
            "dataset.snapshot.create",
            "create_snapshot",
            {"dataset_name": "tank/child", "snapshot_name": "daily", "recursive": True},
            ("tank/child", "daily"),
            {"recursive": True},
            True,
        ),
        (
            "dataset.snapshot.restore",
            "restore_snapshot",
            {"dataset_name": "tank/child", "snapshot_name": "daily", "destructive": True},
            ("tank/child", "daily"),
            {"destructive": True},
            True,
        ),
        (
            "dataset.snapshot.delete",
            "destroy_dataset",
            {"snapshot": "tank/child@daily"},
            ("tank/child@daily",),
            {},
            True,
        ),
        (
            "dataset.mount",
            "mount_dataset",
            {"dataset_name": "tank/child", "recursive": True, "encryption_key": "secret"},
            ("tank/child",),
            {"recursive": True, "encryption_key": "secret"},
            True,
        ),
        (
            "dataset.unmount",
            "unmount_dataset",
            {"dataset_name": "tank/child", "force": True, "unload_key": True},
            ("tank/child",),
            {"force": True, "unload_key": True},
            True,
        ),
        (
            "dataset.load_key",
            "load_key",
            {"dataset_name": "tank/child", "encryption_key": "secret"},
            ("tank/child", "secret"),
            {},
            True,
        ),
        (
            "dataset.unload_key",
            "unload_key",
            {"dataset_name": "tank/child", "recursive": True},
            ("tank/child",),
            {"recursive": True},
            True,
        ),
        (
            "dataset.replicate",
            "replicate_snapshot",
            {
                "snapshot": "tank/child@daily",
                "target": "tank/backup",
                "remote_host": "nas.example",
                "incremental_from": "tank/child@weekly",
                "recursive": True,
                "remote_sudo": True,
                "encrypted": True,
            },
            ("tank/child@daily", "tank/backup"),
            {
                "remote_host": "nas.example",
                "incremental_from": "tank/child@weekly",
                "recursive": True,
                "remote_sudo": True,
                "encrypted": True,
            },
            True,
        ),
        ("disk.list", "list_disks", {}, (), {}, False),
        ("disk.list_unused", "list_unused_disks", {}, (), {}, True),
    ],
)
def test_dispatches_zfs_and_zpool_operations(
    action, handler_name, params, expected_args, expected_kwargs, is_async
):
    target = f"app.core.cockpit_backend.{handler_name}"
    mock_factory = AsyncMock if is_async else MagicMock
    with patch(target, new_callable=mock_factory) as handler:
        handler.return_value = []
        response = dispatch(action, params)

    assert response == {"ok": True, "result": []}
    handler.assert_called_once_with(os.getuid(), *expected_args, **expected_kwargs)


def test_main_emits_bridge_json():
    with patch("app.core.cockpit_backend.sys.stdout") as stdout, patch(
        "app.core.cockpit_backend.dispatch", return_value={"ok": True, "result": []}
    ) as dispatch_action:
        exit_code = main(["pool.status", "{}"])

    assert exit_code == 0
    stdout.write.assert_called_once_with('{"ok":true,"result":[]}\n')
    dispatch_action.assert_called_once_with("pool.status", {})


def test_main_reports_malformed_parameters_as_json():
    output = io.StringIO()
    error_output = io.StringIO()
    with (
        patch("app.core.cockpit_backend.sys.stdout", output),
        patch("app.core.cockpit_backend.sys.stderr", error_output),
    ):
        exit_code = main(["pool.status", "{"])

    assert exit_code == 1
    response = json.loads(output.getvalue())
    assert response["ok"] is False
    assert response["problem"] == "invalid-input"
    assert response["message"]
    assert json.loads(error_output.getvalue()) == response


def test_main_reads_secrets_from_stdin():
    stdin = io.StringIO('{"dataset_name":"tank/child","encryption_key":"private"}')
    with (
        patch("app.core.cockpit_backend.sys.stdin", stdin),
        patch("app.core.cockpit_backend.sys.stdout", io.StringIO()),
        patch("app.core.cockpit_backend.dispatch", return_value={"ok": True, "result": None}) as action,
    ):
        assert main(["dataset.load_key", "-"]) == 0

    action.assert_called_once_with(
        "dataset.load_key",
        {"dataset_name": "tank/child", "encryption_key": "private"},
    )


def test_dispatch_creates_snapshot_schedule_with_validated_values():
    params = {
        "dataset_name": "tank/child",
        "cadence": "weekly",
        "time": "03:30",
        "weekday": "Sun",
        "month_day": 1,
        "retention_count": 12,
        "recursive": True,
    }
    with patch(
        "app.core.cockpit_backend.create_snapshot_schedule",
        new=AsyncMock(return_value={"id": "a" * 32}),
    ) as create_schedule:
        response = dispatch("snapshot.schedule.create", params)

    assert response == {"ok": True, "result": {"id": "a" * 32}}
    create_schedule.assert_awaited_once_with(os.getuid(), params)


def test_main_accepts_schedule_id_argument_from_systemd_service():
    schedule_id = "a" * 32
    with patch(
        "app.core.cockpit_backend.sys.stdout",
        io.StringIO(),
    ), patch(
        "app.core.cockpit_backend.dispatch",
        return_value={"ok": True, "result": None},
    ) as dispatch_action:
        assert main(["snapshot.schedule.run", schedule_id]) == 0

    dispatch_action.assert_called_once_with("snapshot.schedule.run", {"id": schedule_id})


def test_dispatch_rejects_unsafe_disk_paths():
    response = dispatch(
        "pool.create",
        {"name": "tank", "disks": ["/dev/../etc/passwd"], "raid_type": ""},
    )

    assert response["ok"] is False
    assert response["problem"] == "invalid-input"


def test_dispatch_rejects_ssh_option_injection():
    response = dispatch(
        "dataset.replicate",
        {"snapshot": "tank/ds@daily", "target": "tank/backup", "remote_host": "-oProxyCommand=touch"},
    )

    assert response["ok"] is False
    assert response["problem"] == "invalid-input"
