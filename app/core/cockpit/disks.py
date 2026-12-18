from typing import Any

from app.core.cockpit.validation import check_params
from app.core.disk_management import list_disks, list_unused_disks


async def all_disks(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, set())
    return list_disks(uid)


async def unused_disks(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, set())
    return await list_unused_disks(uid)


ACTIONS = {
    "disk.list": all_disks,
    "disk.list_unused": unused_disks,
}
