from typing import Any

from app.core.cockpit.validation import (
    boolean,
    check_params,
    dataset_name,
    optional_key,
    remote_host,
    snapshot_name,
    snapshot_parts,
    string,
    zfs_component,
)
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


async def create_dataset_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"parent", "dataset_name"}, {"create_parents", "encryption_key"})
    parent = dataset_name(string(params, "parent"), "parent")
    name = string(params, "dataset_name")
    if "/" in name:
        raise ValueError("'dataset_name' must be a single name component")
    zfs_component(name, "dataset_name")
    return await create_dataset(
        uid,
        parent,
        name,
        create_parents=boolean(params, "create_parents"),
        encryption_key=optional_key(params),
    )


async def destroy_dataset_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"dataset_name"}, {"recursive"})
    return await destroy_dataset(
        uid,
        dataset_name(string(params, "dataset_name")),
        recursive=boolean(params, "recursive"),
    )


async def list_datasets(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, set(), {"name", "child_datasets", "snapshot", "detailed"})
    name = string(params, "name", optional=True)
    if name is not None:
        name = dataset_name(name, "name")
    return await get_dataset(
        uid,
        dataset_name=name,
        child_datasets=boolean(params, "child_datasets"),
        snapshot=boolean(params, "snapshot"),
        detailed=boolean(params, "detailed"),
    )


async def rename_dataset_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"old_name", "new_name"}, {"create_parents"})
    return await rename_dataset(
        uid,
        dataset_name(string(params, "old_name"), "old_name"),
        dataset_name(string(params, "new_name"), "new_name"),
        create_parents=boolean(params, "create_parents"),
    )


async def create_snapshot_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"dataset_name", "snapshot_name"}, {"recursive"})
    dataset, snapshot = snapshot_parts(params)
    return await create_snapshot(uid, dataset, snapshot, recursive=boolean(params, "recursive"))


async def restore_snapshot_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"dataset_name", "snapshot_name"}, {"destructive"})
    dataset, snapshot = snapshot_parts(params)
    return await restore_snapshot(
        uid,
        dataset,
        snapshot,
        destructive=boolean(params, "destructive"),
    )


async def delete_snapshot_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"snapshot"})
    return await destroy_dataset(uid, snapshot_name(string(params, "snapshot")))


async def mount_dataset_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"dataset_name"}, {"recursive", "encryption_key"})
    return await mount_dataset(
        uid,
        dataset_name(string(params, "dataset_name")),
        recursive=boolean(params, "recursive"),
        encryption_key=optional_key(params),
    )


async def unmount_dataset_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"dataset_name"}, {"force", "unload_key"})
    return await unmount_dataset(
        uid,
        dataset_name(string(params, "dataset_name")),
        force=boolean(params, "force"),
        unload_key=boolean(params, "unload_key"),
    )


async def load_dataset_key(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"dataset_name", "encryption_key"})
    return await load_key(
        uid,
        dataset_name(string(params, "dataset_name")),
        string(params, "encryption_key"),
    )


async def unload_dataset_key(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"dataset_name"}, {"recursive"})
    return await unload_key(
        uid,
        dataset_name(string(params, "dataset_name")),
        recursive=boolean(params, "recursive"),
    )


async def replicate_dataset_snapshot(uid: int, params: dict[str, Any]) -> Any:
    check_params(
        params,
        {"snapshot", "target"},
        {"remote_host", "incremental_from", "recursive", "remote_sudo", "encrypted"},
    )
    snapshot = snapshot_name(string(params, "snapshot"))
    target = dataset_name(string(params, "target"), "target")
    incremental_from = string(params, "incremental_from", optional=True)
    if incremental_from is not None:
        incremental_from = snapshot_name(incremental_from, "incremental_from")
    host = remote_host(string(params, "remote_host", optional=True))
    use_remote_sudo = boolean(params, "remote_sudo")
    if use_remote_sudo and host is None:
        raise ValueError("'remote_sudo' requires 'remote_host'")
    return await replicate_snapshot(
        uid,
        snapshot,
        target,
        remote_host=host,
        incremental_from=incremental_from,
        recursive=boolean(params, "recursive"),
        remote_sudo=use_remote_sudo,
        encrypted=boolean(params, "encrypted"),
    )


ACTIONS = {
    "dataset.create": create_dataset_action,
    "dataset.destroy": destroy_dataset_action,
    "dataset.list": list_datasets,
    "dataset.rename": rename_dataset_action,
    "dataset.snapshot.create": create_snapshot_action,
    "dataset.snapshot.restore": restore_snapshot_action,
    "dataset.snapshot.delete": delete_snapshot_action,
    "dataset.mount": mount_dataset_action,
    "dataset.unmount": unmount_dataset_action,
    "dataset.load_key": load_dataset_key,
    "dataset.unload_key": unload_dataset_key,
    "dataset.replicate": replicate_dataset_snapshot,
}
