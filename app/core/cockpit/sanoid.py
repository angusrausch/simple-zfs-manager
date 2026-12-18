from typing import Any

from app.core.cockpit.validation import check_params
from app.core.zfs.sanoid_config import read_sanoid_config, save_sanoid_config


async def read_config(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, set())
    return await read_sanoid_config(uid)


async def save_config(uid: int, params: dict[str, Any]) -> Any:
    check_params(params, set(), {"config", "sections"})
    if ("config" in params) == ("sections" in params):
        raise ValueError("Provide exactly one of 'sections' or 'config'")
    policy = params["sections"] if "sections" in params else params["config"]
    return await save_sanoid_config(uid, policy)


ACTIONS = {
    "sanoid.config.read": read_config,
    "sanoid.config.save": save_config,
}
