import asyncio
import json
import logging
import os
import sys
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Coroutine

from pydantic import BaseModel

from app.core.cockpit import datasets, disks, pools, sanoid
from app.core.errors import ZFSCommandFailedError

audit_logger = logging.getLogger("app.audit")
Action = Callable[[int, dict[str, Any]], Coroutine[Any, Any, Any]]
ACTIONS: dict[str, Action] = {
    **pools.ACTIONS,
    **datasets.ACTIONS,
    **disks.ACTIONS,
    **sanoid.ACTIONS,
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
    handler = ACTIONS.get(action)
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
