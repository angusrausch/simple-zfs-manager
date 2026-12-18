import io
import json
import os
from unittest.mock import AsyncMock, patch

from app.core.cockpit.bridge import dispatch, main
from app.core.zfs.models import ImportablePool, PoolState


def test_dispatch_serializes_pool_models():
    pool = PoolState(name="tank", health="ONLINE", size=100, allocated=25, free=75)
    with patch("app.core.cockpit.pools.get_pool_status", new=AsyncMock(return_value=[pool])):
        response = dispatch("pool.status", {})

    assert response["ok"] is True
    assert response["result"][0]["name"] == "tank"
    assert response["result"][0]["health"] == "ONLINE"


def test_importable_pool_ids_remain_exact_decimal_strings():
    pool_id = 18085005307675234832
    pool = ImportablePool(name="tank", id=pool_id, healthy=True)
    with patch("app.core.cockpit.pools.get_importable_pools", new=AsyncMock(return_value=[pool])):
        response = dispatch("pool.importable", {})
    assert response["result"] == [{"name": "tank", "id": str(pool_id), "healthy": True}]


def test_pool_import_accepts_exact_decimal_id_string():
    pool_id = 18085005307675234832
    with patch(
        "app.core.cockpit.pools.import_pool",
        new=AsyncMock(return_value=None),
    ) as import_pool:
        response = dispatch("pool.import", {"id": str(pool_id)})
    assert response == {"ok": True, "result": None}
    import_pool.assert_awaited_once_with(os.getuid(), pool_id, None)


def test_bridge_rejects_unknown_actions_and_invalid_parameters():
    assert dispatch("system.command", {})["problem"] == "unknown-action"
    response = dispatch("dataset.list", {"detailed": "yes"})
    assert response == {
        "ok": False,
        "problem": "invalid-input",
        "message": "'detailed' must be a boolean",
    }


def test_main_emits_bridge_json():
    with patch("app.core.cockpit.bridge.sys.stdout") as stdout, patch(
        "app.core.cockpit.bridge.dispatch",
        return_value={"ok": True, "result": []},
    ) as dispatch_action:
        exit_code = main(["pool.status", "{}"])

    assert exit_code == 0
    stdout.write.assert_called_once_with('{"ok":true,"result":[]}\n')
    dispatch_action.assert_called_once_with("pool.status", {})


def test_main_reports_malformed_parameters_as_json():
    output = io.StringIO()
    error_output = io.StringIO()
    with (
        patch("app.core.cockpit.bridge.sys.stdout", output),
        patch("app.core.cockpit.bridge.sys.stderr", error_output),
    ):
        exit_code = main(["pool.status", "{"])

    assert exit_code == 1
    response = json.loads(output.getvalue())
    assert response["ok"] is False
    assert response["problem"] == "invalid-input"
    assert json.loads(error_output.getvalue()) == response


def test_main_reads_secrets_from_stdin():
    stdin = io.StringIO('{"dataset_name":"tank/child","encryption_key":"private"}')
    with (
        patch("app.core.cockpit.bridge.sys.stdin", stdin),
        patch("app.core.cockpit.bridge.sys.stdout", io.StringIO()),
        patch(
            "app.core.cockpit.bridge.dispatch",
            return_value={"ok": True, "result": None},
        ) as dispatch_action,
    ):
        assert main(["dataset.load_key", "-"]) == 0
    dispatch_action.assert_called_once_with(
        "dataset.load_key",
        {"dataset_name": "tank/child", "encryption_key": "private"},
    )
