import re
from pathlib import Path
from typing import Any, overload

NAME_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-")
DISK_PATH = re.compile(r"^/dev/[A-Za-z0-9_./:+-]+$")
REMOTE_HOST = re.compile(r"^[A-Za-z0-9_.@:%\[\]-]+$")


def check_params(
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


@overload
def string(params: dict[str, Any], key: str, *, optional: bool = False) -> str: ...


@overload
def string(params: dict[str, Any], key: str, *, optional: bool) -> str | None: ...


def string(params: dict[str, Any], key: str, *, optional: bool = False) -> str | None:
    value = params.get(key)
    if optional and value in (None, ""):
        return None
    if not isinstance(value, str) or not value:
        raise ValueError(f"'{key}' must be a non-empty string")
    return value


def boolean(params: dict[str, Any], key: str, default: bool = False) -> bool:
    value = params.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"'{key}' must be a boolean")
    return value


def integer(params: dict[str, Any], key: str) -> int:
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


def zfs_component(value: str, field: str) -> str:
    if (
        not value
        or value in {".", ".."}
        or value.startswith("-")
        or any(char not in NAME_CHARACTERS for char in value)
    ):
        raise ValueError(f"'{field}' contains an invalid ZFS name")
    return value


def pool_name(value: str, field: str = "name") -> str:
    if "/" in value or "@" in value or "#" in value:
        raise ValueError(f"'{field}' must be a pool name")
    return zfs_component(value, field)


def dataset_name(value: str, field: str = "dataset_name") -> str:
    if "@" in value or "#" in value:
        raise ValueError(f"'{field}' must be a dataset name")
    parts = value.split("/")
    if any(not part for part in parts):
        raise ValueError(f"'{field}' contains an invalid ZFS name")
    for part in parts:
        zfs_component(part, field)
    return value


def snapshot_name(value: str, field: str = "snapshot") -> str:
    if value.count("@") != 1:
        raise ValueError(f"'{field}' must be a dataset@snapshot name")
    dataset, snapshot = value.split("@")
    dataset_name(dataset, field)
    if not snapshot or any(char not in NAME_CHARACTERS for char in snapshot):
        raise ValueError(f"'{field}' contains an invalid snapshot name")
    return value


def snapshot_parts(params: dict[str, Any]) -> tuple[str, str]:
    dataset = dataset_name(string(params, "dataset_name"))
    snapshot = zfs_component(string(params, "snapshot_name"), "snapshot_name")
    return dataset, snapshot


def optional_key(params: dict[str, Any], key: str = "encryption_key") -> str | None:
    value = params.get(key)
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValueError(f"'{key}' must be a string")
    return value


def optional_pool_name(params: dict[str, Any], key: str = "name") -> str | None:
    value = string(params, key, optional=True)
    return pool_name(value, key) if value is not None else None


def disk_paths(params: dict[str, Any]) -> list[str]:
    value = params.get("disks")
    if not isinstance(value, list) or not value:
        raise ValueError("'disks' must be a non-empty list of /dev paths")
    if any(
        not isinstance(path, str)
        or not DISK_PATH.fullmatch(path)
        or ".." in Path(path).parts
        for path in value
    ):
        raise ValueError("'disks' must contain valid /dev paths")
    if len(set(value)) != len(value):
        raise ValueError("'disks' must not contain duplicates")
    return value


def remote_host(value: str | None) -> str | None:
    if value in (None, ""):
        return None
    if not REMOTE_HOST.fullmatch(value) or value.startswith("-"):
        raise ValueError("'remote_host' must be a valid SSH destination")
    return value
