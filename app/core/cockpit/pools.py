from typing import Any

from app.core.cockpit.validation import (
    boolean,
    check_params,
    disk_paths,
    integer,
    optional_pool_name,
    pool_name,
    string,
)
from app.core.zfs.models import RaidType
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


async def list_pools(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, set(), {"name"})
    return await list_pool(uid, optional_pool_name(params))


async def pool_status(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, set(), {"name"})
    return await get_pool_status(uid, optional_pool_name(params))


async def importable_pools(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, set())
    pools = await get_importable_pools(uid)
    return [
        {"name": pool.name, "id": str(pool.id), "healthy": pool.healthy}
        for pool in pools
    ]


async def import_pool_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"id"}, {"custom_name"})
    pool_id = integer(params, "id")
    custom_name = string(params, "custom_name", optional=True)
    if custom_name is not None:
        custom_name = pool_name(custom_name, "custom_name")
    return await import_pool(uid, pool_id, custom_name)


async def export_pool_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"name"}, {"force"})
    return await export_pool(
        uid,
        pool_name(string(params, "name")),
        force=boolean(params, "force"),
    )


async def create_pool_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"name", "disks", "raid_type"}, {"force"})
    name = pool_name(string(params, "name"))
    disks = disk_paths(params)
    raid_value = params.get("raid_type")
    if not isinstance(raid_value, str):
        raise ValueError("'raid_type' must be a string")
    try:
        raid_type = RaidType.STRIPE if raid_value == "stripe" else RaidType(raid_value)
    except ValueError as exc:
        raise ValueError("'raid_type' is not supported") from exc
    return await create_pool(uid, name, disks, raid_type, force=boolean(params, "force"))


async def destroy_pool_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"name"}, {"force"})
    return await destroy_pool(
        uid,
        pool_name(string(params, "name")),
        force=boolean(params, "force"),
    )


async def scrub_pool_action(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, {"name"})
    return await scrub_pool(uid, pool_name(string(params, "name")))


async def used_disks(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, set())
    return await get_used_disks(uid)


ACTIONS = {
    "pool.list": list_pools,
    "pool.status": pool_status,
    "pool.importable": importable_pools,
    "pool.import": import_pool_action,
    "pool.export": export_pool_action,
    "pool.create": create_pool_action,
    "pool.destroy": destroy_pool_action,
    "pool.scrub": scrub_pool_action,
    "pool.used_disks": used_disks,
}
