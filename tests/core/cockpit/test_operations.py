import os
from unittest.mock import AsyncMock, patch

import pytest

from app.core.cockpit.bridge import dispatch
from app.core.zfs.models import RaidType


@pytest.mark.parametrize(
    ("action", "target", "params", "args", "kwargs"),
    [
        ("pool.list", "app.core.cockpit.pools.list_pool", {}, (None,), {}),
        ("pool.importable", "app.core.cockpit.pools.get_importable_pools", {}, (), {}),
        ("pool.export", "app.core.cockpit.pools.export_pool", {"name": "tank", "force": True}, ("tank",), {"force": True}),
        ("pool.create", "app.core.cockpit.pools.create_pool", {"name": "tank", "disks": ["/dev/sda"], "raid_type": "mirror", "force": True}, ("tank", ["/dev/sda"], RaidType.MIRROR), {"force": True}),
        ("pool.destroy", "app.core.cockpit.pools.destroy_pool", {"name": "tank"}, ("tank",), {"force": False}),
        ("pool.scrub", "app.core.cockpit.pools.scrub_pool", {"name": "tank"}, ("tank",), {}),
        ("pool.used_disks", "app.core.cockpit.pools.get_used_disks", {}, (), {}),
        ("dataset.create", "app.core.cockpit.datasets.create_dataset", {"parent": "tank", "dataset_name": "child", "create_parents": True, "encryption_key": "secret"}, ("tank", "child"), {"create_parents": True, "encryption_key": "secret"}),
        ("dataset.destroy", "app.core.cockpit.datasets.destroy_dataset", {"dataset_name": "tank/child", "recursive": True}, ("tank/child",), {"recursive": True}),
        ("dataset.rename", "app.core.cockpit.datasets.rename_dataset", {"old_name": "tank/old", "new_name": "tank/new", "create_parents": True}, ("tank/old", "tank/new"), {"create_parents": True}),
        ("dataset.snapshot.create", "app.core.cockpit.datasets.create_snapshot", {"dataset_name": "tank/child", "snapshot_name": "daily", "recursive": True}, ("tank/child", "daily"), {"recursive": True}),
        ("dataset.snapshot.restore", "app.core.cockpit.datasets.restore_snapshot", {"dataset_name": "tank/child", "snapshot_name": "daily", "destructive": True}, ("tank/child", "daily"), {"destructive": True}),
        ("dataset.snapshot.delete", "app.core.cockpit.datasets.destroy_dataset", {"snapshot": "tank/child@daily"}, ("tank/child@daily",), {}),
        ("dataset.mount", "app.core.cockpit.datasets.mount_dataset", {"dataset_name": "tank/child", "recursive": True, "encryption_key": "secret"}, ("tank/child",), {"recursive": True, "encryption_key": "secret"}),
        ("dataset.unmount", "app.core.cockpit.datasets.unmount_dataset", {"dataset_name": "tank/child", "force": True, "unload_key": True}, ("tank/child",), {"force": True, "unload_key": True}),
        ("dataset.load_key", "app.core.cockpit.datasets.load_key", {"dataset_name": "tank/child", "encryption_key": "secret"}, ("tank/child", "secret"), {}),
        ("dataset.unload_key", "app.core.cockpit.datasets.unload_key", {"dataset_name": "tank/child", "recursive": True}, ("tank/child",), {"recursive": True}),
        ("dataset.replicate", "app.core.cockpit.datasets.replicate_snapshot", {"snapshot": "tank/child@daily", "target": "tank/backup", "remote_host": "nas.example", "incremental_from": "tank/child@weekly", "recursive": True, "remote_sudo": True, "encrypted": True}, ("tank/child@daily", "tank/backup"), {"remote_host": "nas.example", "incremental_from": "tank/child@weekly", "recursive": True, "remote_sudo": True, "encrypted": True}),
    ],
)
def test_dispatch_preserves_zfs_operation_arguments(action, target, params, args, kwargs):
    with patch(target, new=AsyncMock(return_value=[])) as operation:
        response = dispatch(action, params)
    assert response == {"ok": True, "result": []}
    operation.assert_awaited_once_with(os.getuid(), *args, **kwargs)


def test_disk_actions_preserve_sync_and_async_handlers():
    with patch("app.core.cockpit.disks.list_disks", return_value=[]) as all_disks, patch(
        "app.core.cockpit.disks.list_unused_disks",
        new=AsyncMock(return_value=[]),
    ) as unused_disks:
        assert dispatch("disk.list", {}) == {"ok": True, "result": []}
        assert dispatch("disk.list_unused", {}) == {"ok": True, "result": []}
    all_disks.assert_called_once_with(os.getuid())
    unused_disks.assert_awaited_once_with(os.getuid())


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("pool.create", {"name": "tank", "disks": ["/dev/../etc/passwd"], "raid_type": "stripe"}),
        ("dataset.replicate", {"snapshot": "tank/data@daily", "target": "tank/backup", "remote_host": "-oProxyCommand=touch"}),
    ],
)
def test_dispatch_rejects_unsafe_values(action, params):
    response = dispatch(action, params)
    assert response["ok"] is False
    assert response["problem"] == "invalid-input"
