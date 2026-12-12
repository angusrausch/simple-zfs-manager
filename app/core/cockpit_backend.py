import asyncio
import json
import logging
import os
import re
import sys
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Coroutine

from pydantic import BaseModel

from app.core.disk_management import list_disks, list_unused_disks
from app.core.errors import ZFSCommandFailedError
from app.core.snapshot_schedules import (
    create_snapshot_schedule,
    delete_snapshot_schedule,
    list_snapshot_schedules,
    run_snapshot_schedule,
    set_snapshot_schedule_enabled,
    update_snapshot_schedule,
)
from app.core.zfs.models import RaidType
from app.core.zfs.zfs import (
    create_dataset,
    create_snapshot,
    destroy_dataset,
    get_dataset,
    load_key,
    mount_dataset,
    rename_dataset,
    replicate_snapshot,
    restore_snapshot,
    unload_key,
    unmount_dataset,
)
from app.core.zfs.zpool import (
    create_pool,
    destroy_pool,
    export_pool,
    get_importable_pools,
    get_pool_status,
    get_used_disks,
    import_pool,
    list_pool,
    scrub_pool,
)

audit_logger = logging.getLogger("app.audit")

Action = Callable[[int, dict[str, Any]], Coroutine[Any, Any, Any]]
_NAME_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-")
_DISK_PATH = re.compile(r"^/dev/[A-Za-z0-9_./:+-]+$")
_REMOTE_HOST = re.compile(r"^[A-Za-z0-9_.@:%\[\]-]+$")


def _check_params(
    params: dict[str, Any],
    required: set[str],
    optional: set[str] | frozenset[str] = frozenset(),
) -> None:
    missing = required - params.keys()
    extra = params.keys() - required - optional
    if missing:
        raise ValueError(f"Missing parameters: {', '.join(sorted(missing))}")
    if extra:
        raise ValueError(f"Unexpected parameters: {', '.join(sorted(extra))}")


def _string(params: dict[str, Any], key: str, *, optional: bool = False) -> str | None:
    value = params.get(key)
    if optional and value in (None, ""):
        return None
    if not isinstance(value, str) or not value:
        raise ValueError(f"'{key}' must be a non-empty string")
    return value


def _boolean(params: dict[str, Any], key: str, default: bool = False) -> bool:
    value = params.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"'{key}' must be a boolean")
    return value


def _integer(params: dict[str, Any], key: str) -> int:
    value = params.get(key)
    if isinstance(value, bool):
        raise ValueError(f"'{key}' must be a non-negative integer")
    if isinstance(value, int):
        result = value
    elif isinstance(value, str) and value.isdecimal():
        result = int(value)
    else:
        raise ValueError(f"'{key}' must be a non-negative integer")
    if result < 0:
        raise ValueError(f"'{key}' must be a non-negative integer")
    return result


def _zfs_component(value: str, field: str) -> str:
    if (
        not value
        or value in {".", ".."}
        or value.startswith("-")
        or any(char not in _NAME_CHARACTERS for char in value)
    ):
        raise ValueError(f"'{field}' contains an invalid ZFS name")
    return value


def _pool_name(value: str, field: str = "name") -> str:
    if "/" in value or "@" in value or "#" in value:
        raise ValueError(f"'{field}' must be a pool name")
    return _zfs_component(value, field)


def _dataset_name(value: str, field: str = "dataset_name") -> str:
    if "@" in value or "#" in value:
        raise ValueError(f"'{field}' must be a dataset name")
    parts = value.split("/")
    if any(not part for part in parts):
        raise ValueError(f"'{field}' contains an invalid ZFS name")
    for part in parts:
        _zfs_component(part, field)
    return value


def _snapshot_name(value: str, field: str = "snapshot") -> str:
    if value.count("@") != 1:
        raise ValueError(f"'{field}' must be a dataset@snapshot name")
    dataset, snapshot = value.split("@")
    _dataset_name(dataset, field)
    if not snapshot or any(char not in _NAME_CHARACTERS for char in snapshot):
        raise ValueError(f"'{field}' contains an invalid snapshot name")
    return value


def _snapshot_parts(params: dict[str, Any]) -> tuple[str, str]:
    dataset = _dataset_name(_string(params, "dataset_name"))
    snapshot = _zfs_component(_string(params, "snapshot_name"), "snapshot_name")
    return dataset, snapshot


def _optional_key(params: dict[str, Any], key: str = "encryption_key") -> str | None:
    value = params.get(key)
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValueError(f"'{key}' must be a string")
    return value


def _optional_pool_name(params: dict[str, Any], key: str = "name") -> str | None:
    value = _string(params, key, optional=True)
    return _pool_name(value, key) if value is not None else None


def _disk_paths(params: dict[str, Any]) -> list[str]:
    value = params.get("disks")
    if not isinstance(value, list) or not value:
        raise ValueError("'disks' must be a non-empty list of /dev paths")
    if any(
        not isinstance(path, str)
        or not _DISK_PATH.fullmatch(path)
        or ".." in Path(path).parts
        for path in value
    ):
        raise ValueError("'disks' must contain valid /dev paths")
    if len(set(value)) != len(value):
        raise ValueError("'disks' must not contain duplicates")
    return value


def _remote_host(value: str | None) -> str | None:
    if value in (None, ""):
        return None
    if not _REMOTE_HOST.fullmatch(value) or value.startswith("-"):
        raise ValueError("'remote_host' must be a valid SSH destination")
    return value


async def _pool_list(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, set(), {"name"})
    return await list_pool(uid, _optional_pool_name(params))


async def _pool_status(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, set(), {"name"})
    return await get_pool_status(uid, _optional_pool_name(params))


async def _pool_importable(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, set())
    pools = await get_importable_pools(uid)
    return [
        {"name": pool.name, "id": str(pool.id), "healthy": pool.healthy}
        for pool in pools
    ]


async def _pool_import(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"id"}, {"custom_name"})
    pool_id = _integer(params, "id")
    custom_name = _string(params, "custom_name", optional=True)
    if custom_name is not None:
        custom_name = _pool_name(custom_name, "custom_name")
    return await import_pool(uid, pool_id, custom_name)


async def _pool_export(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"name"}, {"force"})
    name = _pool_name(_string(params, "name"))
    return await export_pool(uid, name, force=_boolean(params, "force"))


async def _pool_create(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"name", "disks", "raid_type"}, {"force"})
    name = _pool_name(_string(params, "name"))
    disks = _disk_paths(params)
    raid_value = params.get("raid_type")
    if not isinstance(raid_value, str):
        raise ValueError("'raid_type' must be a string")
    try:
        raid_type = RaidType.STRIPE if raid_value == "stripe" else RaidType(raid_value)
    except ValueError as exc:
        raise ValueError("'raid_type' is not supported") from exc
    return await create_pool(uid, name, disks, raid_type, force=_boolean(params, "force"))


async def _pool_destroy(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"name"}, {"force"})
    name = _pool_name(_string(params, "name"))
    return await destroy_pool(uid, name, force=_boolean(params, "force"))


async def _pool_scrub(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"name"})
    return await scrub_pool(uid, _pool_name(_string(params, "name")))


async def _pool_used_disks(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, set())
    return await get_used_disks(uid)


async def _dataset_create(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"parent", "dataset_name"}, {"create_parents", "encryption_key"})
    parent = _dataset_name(_string(params, "parent"), "parent")
    dataset_name = _string(params, "dataset_name")
    if "/" in dataset_name:
        raise ValueError("'dataset_name' must be a single name component")
    _zfs_component(dataset_name, "dataset_name")
    return await create_dataset(
        uid,
        parent,
        dataset_name,
        create_parents=_boolean(params, "create_parents"),
        encryption_key=_optional_key(params),
    )


async def _dataset_destroy(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"dataset_name"}, {"recursive"})
    return await destroy_dataset(
        uid,
        _dataset_name(_string(params, "dataset_name")),
        recursive=_boolean(params, "recursive"),
    )


async def _dataset_list(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, set(), {"name", "child_datasets", "snapshot", "detailed"})
    dataset_name = _string(params, "name", optional=True)
    if dataset_name is not None:
        dataset_name = _dataset_name(dataset_name, "name")
    return await get_dataset(
        uid,
        dataset_name=dataset_name,
        child_datasets=_boolean(params, "child_datasets"),
        snapshot=_boolean(params, "snapshot"),
        detailed=_boolean(params, "detailed"),
    )


async def _dataset_rename(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"old_name", "new_name"}, {"create_parents"})
    old_name = _dataset_name(_string(params, "old_name"), "old_name")
    new_name = _dataset_name(_string(params, "new_name"), "new_name")
    return await rename_dataset(uid, old_name, new_name, create_parents=_boolean(params, "create_parents"))


async def _dataset_snapshot_create(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"dataset_name", "snapshot_name"}, {"recursive"})
    dataset, snapshot = _snapshot_parts(params)
    return await create_snapshot(uid, dataset, snapshot, recursive=_boolean(params, "recursive"))


async def _dataset_snapshot_restore(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"dataset_name", "snapshot_name"}, {"destructive"})
    dataset, snapshot = _snapshot_parts(params)
    return await restore_snapshot(uid, dataset, snapshot, destructive=_boolean(params, "destructive"))


async def _dataset_snapshot_delete(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"snapshot"})
    return await destroy_dataset(uid, _snapshot_name(_string(params, "snapshot")))


async def _dataset_mount(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"dataset_name"}, {"recursive", "encryption_key"})
    return await mount_dataset(
        uid,
        _dataset_name(_string(params, "dataset_name")),
        recursive=_boolean(params, "recursive"),
        encryption_key=_optional_key(params),
    )


async def _dataset_unmount(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"dataset_name"}, {"force", "unload_key"})
    return await unmount_dataset(
        uid,
        _dataset_name(_string(params, "dataset_name")),
        force=_boolean(params, "force"),
        unload_key=_boolean(params, "unload_key"),
    )


async def _dataset_load_key(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"dataset_name", "encryption_key"})
    key = _string(params, "encryption_key")
    return await load_key(uid, _dataset_name(_string(params, "dataset_name")), key)


async def _dataset_unload_key(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"dataset_name"}, {"recursive"})
    return await unload_key(
        uid,
        _dataset_name(_string(params, "dataset_name")),
        recursive=_boolean(params, "recursive"),
    )


async def _dataset_replicate(uid: int, params: dict[str, Any]) -> Any:
    _check_params(
        params,
        {"snapshot", "target"},
        {"remote_host", "incremental_from", "recursive", "remote_sudo", "encrypted"},
    )
    snapshot = _snapshot_name(_string(params, "snapshot"))
    target = _dataset_name(_string(params, "target"), "target")
    incremental_from = _string(params, "incremental_from", optional=True)
    if incremental_from is not None:
        incremental_from = _snapshot_name(incremental_from, "incremental_from")
    remote_host = _remote_host(_string(params, "remote_host", optional=True))
    remote_sudo = _boolean(params, "remote_sudo")
    if remote_sudo and remote_host is None:
        raise ValueError("'remote_sudo' requires 'remote_host'")
    return await replicate_snapshot(
        uid,
        snapshot,
        target,
        remote_host=remote_host,
        incremental_from=incremental_from,
        recursive=_boolean(params, "recursive"),
        remote_sudo=remote_sudo,
        encrypted=_boolean(params, "encrypted"),
    )


def _snapshot_schedule_values(params: dict[str, Any]) -> dict[str, Any]:
    return {
        "dataset_name": _dataset_name(_string(params, "dataset_name")),
        "cadence": _string(params, "cadence"),
        "time": _string(params, "time"),
        "weekday": _string(params, "weekday"),
        "month_day": _integer(params, "month_day"),
        "retention_count": _integer(params, "retention_count"),
        "recursive": _boolean(params, "recursive"),
    }


async def _snapshot_schedule_list(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, set())
    return await list_snapshot_schedules(uid)


async def _snapshot_schedule_create(uid: int, params: dict[str, Any]) -> Any:
    _check_params(
        params,
        {"dataset_name", "cadence", "time", "weekday", "month_day", "retention_count"},
        {"recursive"},
    )
    return await create_snapshot_schedule(uid, _snapshot_schedule_values(params))


async def _snapshot_schedule_update(uid: int, params: dict[str, Any]) -> Any:
    _check_params(
        params,
        {"id", "dataset_name", "cadence", "time", "weekday", "month_day", "retention_count"},
        {"recursive"},
    )
    schedule_id = _string(params, "id")
    return await update_snapshot_schedule(uid, schedule_id, _snapshot_schedule_values(params))


async def _snapshot_schedule_set_enabled(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"id", "enabled"})
    return await set_snapshot_schedule_enabled(
        uid,
        _string(params, "id"),
        _boolean(params, "enabled"),
    )


async def _snapshot_schedule_delete(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"id"})
    return await delete_snapshot_schedule(uid, _string(params, "id"))


async def _snapshot_schedule_run(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, {"id"})
    return await run_snapshot_schedule(uid, _string(params, "id"))


async def _disk_list(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, set())
    return list_disks(uid)


async def _disk_list_unused(uid: int, params: dict[str, Any]) -> Any:
    _check_params(params, set())
    return await list_unused_disks(uid)


_ACTIONS: dict[str, Action] = {
    "pool.list": _pool_list,
    "pool.status": _pool_status,
    "pool.importable": _pool_importable,
    "pool.import": _pool_import,
    "pool.export": _pool_export,
    "pool.create": _pool_create,
    "pool.destroy": _pool_destroy,
    "pool.scrub": _pool_scrub,
    "pool.used_disks": _pool_used_disks,
    "dataset.create": _dataset_create,
    "dataset.destroy": _dataset_destroy,
    "dataset.list": _dataset_list,
    "dataset.rename": _dataset_rename,
    "dataset.snapshot.create": _dataset_snapshot_create,
    "dataset.snapshot.restore": _dataset_snapshot_restore,
    "dataset.snapshot.delete": _dataset_snapshot_delete,
    "dataset.mount": _dataset_mount,
    "dataset.unmount": _dataset_unmount,
    "dataset.load_key": _dataset_load_key,
    "dataset.unload_key": _dataset_unload_key,
    "dataset.replicate": _dataset_replicate,
    "snapshot.schedule.list": _snapshot_schedule_list,
    "snapshot.schedule.create": _snapshot_schedule_create,
    "snapshot.schedule.update": _snapshot_schedule_update,
    "snapshot.schedule.set_enabled": _snapshot_schedule_set_enabled,
    "snapshot.schedule.delete": _snapshot_schedule_delete,
    "snapshot.schedule.run": _snapshot_schedule_run,
    "disk.list": _disk_list,
    "disk.list_unused": _disk_list_unused,
}


def _uid() -> int:
    return os.getuid()


def _to_jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {key: _to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(item) for item in value]
    return value


def _problem_for(exc: Exception) -> str:
    if isinstance(exc, PermissionError):
        return "access-denied"
    if isinstance(exc, (ValueError, TypeError, json.JSONDecodeError)):
        return "invalid-input"
    if isinstance(exc, (FileNotFoundError, KeyError)):
        return "not-found"
    if isinstance(exc, ZFSCommandFailedError):
        return "zfs-command-failed"
    if isinstance(exc, AssertionError):
        return "command-version-error"
    return "internal-error"


def dispatch(action: str, params: dict[str, Any]) -> dict[str, Any]:
    """Run one allowlisted Cockpit bridge action."""
    handler = _ACTIONS.get(action)
    if handler is None:
        return {"ok": False, "problem": "unknown-action", "message": f"Unknown action: {action}"}
    if not isinstance(params, dict):
        return {"ok": False, "problem": "invalid-input", "message": "Parameters must be a JSON object"}

    try:
        result = asyncio.run(handler(_uid(), params))
        return {"ok": True, "result": _to_jsonable(result)}
    except Exception as exc:
        audit_logger.exception("[COCKPIT] Backend action %s failed", action)
        return {"ok": False, "problem": _problem_for(exc), "message": str(exc)}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        response = {
            "ok": False,
            "problem": "invalid-input",
            "message": "Usage: zfs-cli <action> [json_params|-]",
        }
    elif len(args) > 2:
        response = {
            "ok": False,
            "problem": "invalid-input",
            "message": "Expected one action and at most one JSON parameters argument",
        }
    else:
        try:
            if len(args) == 1:
                params = {}
            elif args[0] == "snapshot.schedule.run" and args[1] != "-":
                params = {"id": args[1]}
            elif args[1] == "-":
                params = json.loads(sys.stdin.read() or "{}")
            else:
                params = json.loads(args[1])
            response = dispatch(args[0], params)
        except (json.JSONDecodeError, ValueError) as exc:
            response = {"ok": False, "problem": "invalid-input", "message": str(exc)}

    encoded = json.dumps(response, separators=(",", ":"))
    sys.stdout.write(encoded + "\n")
    if not response["ok"]:
        sys.stderr.write(encoded + "\n")
    return 0 if response["ok"] else 1
