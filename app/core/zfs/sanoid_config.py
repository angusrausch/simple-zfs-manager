import configparser
import fcntl
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from app.core.system.runner import async_run_command

SANOID_DIRECTORY = Path("/etc/sanoid")
SANOID_CONFIG = SANOID_DIRECTORY / "sanoid.conf"
SANOID_DEFAULTS = Path("/usr/share/sanoid/sanoid.defaults.conf")
SANOID_LOCK = Path("/run/lock/simple-zfs-manager-sanoid.lock")
SYSTEMCTL = "/usr/bin/systemctl"
_DATASET_COMPONENT = re.compile(r"^[A-Za-z0-9_.:-]+$")
_TEMPLATE_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
_MAX_CONFIG_LENGTH = 256 * 1024
_MAX_SECTION_COUNT = 1024


def _validate_dataset(dataset: str) -> None:
    components = dataset.split("/")
    if not dataset or any(
        not _DATASET_COMPONENT.fullmatch(component)
        or component in {".", ".."}
        or component.startswith("-")
        for component in components
    ):
        raise ValueError(f"Invalid Sanoid dataset section: [{dataset}]")


def _read_sanoid_defaults() -> tuple[set[str], dict[str, str], set[str]]:
    if not SANOID_DEFAULTS.is_file():
        raise FileNotFoundError(f"Sanoid defaults file not found: {SANOID_DEFAULTS}")
    defaults = configparser.ConfigParser(interpolation=None)
    defaults.optionxform = str.lower
    try:
        defaults.read(SANOID_DEFAULTS, encoding="utf-8")
        default_options = dict(defaults.items("template_default", raw=True))
    except (configparser.Error, OSError) as exc:
        raise RuntimeError(f"Could not read Sanoid defaults: {exc}") from exc
    return set(default_options), default_options, {
        section.removeprefix("template_")
        for section in defaults.sections()
        if section.startswith("template_")
    }


def _parse_config(config_text: Any) -> configparser.ConfigParser:
    if not isinstance(config_text, str):
        raise ValueError("'config' must be a string")
    if len(config_text) > _MAX_CONFIG_LENGTH or "\0" in config_text:
        raise ValueError("Sanoid configuration is too large or contains a NUL character")
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str.lower
    try:
        parser.read_string(config_text)
    except configparser.Error as exc:
        raise ValueError(f"Invalid Sanoid configuration: {exc}") from exc
    if parser.defaults():
        raise ValueError("The [DEFAULT] section is not supported in Sanoid configuration")
    allowed_options, _, default_templates = _read_sanoid_defaults()

    templates = {
        section.removeprefix("template_")
        for section in parser.sections()
        if section.startswith("template_")
    }
    templates.update(default_templates)
    for section in parser.sections():
        if section == "version":
            unknown = set(parser.options(section)) - {"version"}
        elif section.startswith("template_"):
            template_name = section.removeprefix("template_")
            if not template_name or not _TEMPLATE_NAME.fullmatch(template_name):
                raise ValueError(f"Invalid Sanoid template section: [{section}]")
            unknown = set(parser.options(section)) - allowed_options
        else:
            if section.startswith("template"):
                raise ValueError(f"Template section must use the 'template_' prefix: [{section}]")
            _validate_dataset(section)
            unknown = set(parser.options(section)) - allowed_options
            template = parser.get(section, "use_template", fallback="")
            for template_name in (name.strip() for name in template.split(",")):
                if template_name and template_name not in templates:
                    raise ValueError(f"Unknown Sanoid template '{template_name}' in [{section}]")
        if unknown:
            raise ValueError(
                f"Unsupported Sanoid options in [{section}]: {', '.join(sorted(unknown))}"
            )
    return parser


def _serialize_sections(sections: Any) -> str:
    if not isinstance(sections, list) or len(sections) > _MAX_SECTION_COUNT:
        raise ValueError("'sections' must be a list of Sanoid policy sections")
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str.lower
    for section in sections:
        if not isinstance(section, dict) or set(section) != {"name", "options"}:
            raise ValueError("Each policy section must contain only 'name' and 'options'")
        name = section["name"]
        options = section["options"]
        if not isinstance(name, str) or not name or len(name) > 255 or name.lower() == "default":
            raise ValueError("Each policy section must have a valid name")
        if not isinstance(options, dict):
            raise ValueError(f"Options for [{name}] must be an object")
        try:
            parser.add_section(name)
            for key, value in options.items():
                if (
                    not isinstance(key, str)
                    or not isinstance(value, str)
                    or not key
                    or any(char in key + value for char in "\r\n\0")
                ):
                    raise ValueError(f"Invalid option in [{name}]")
                parser.set(name, key, value)
        except configparser.Error as exc:
            raise ValueError(f"Invalid Sanoid policy section [{name}]: {exc}") from exc
    contents = "\n\n".join(
        "\n".join(
            [f"[{section}]"]
            + [f"{key} = {value}" for key, value in parser.items(section, raw=True)]
        )
        for section in parser.sections()
    )
    contents = f"{contents}\n" if contents else ""
    _parse_config(contents)
    return contents


def _atomic_write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_path = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(file_descriptor, mode)
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as temporary_file:
            temporary_file.write(text)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, path)
    finally:
        if os.path.exists(temporary_path):
            os.unlink(temporary_path)


async def _validate_with_sanoid(uid: int, config_text: str) -> None:
    sanoid = shutil.which("sanoid") or "/usr/sbin/sanoid"
    if not Path(sanoid).is_file():
        raise FileNotFoundError("Sanoid is not installed; rerun the Cockpit installer")
    with tempfile.TemporaryDirectory(prefix="simple-zfs-manager-sanoid-") as directory:
        root = Path(directory)
        config_directory = root / "config"
        cache_directory = root / "cache"
        run_directory = root / "run"
        config_directory.mkdir()
        cache_directory.mkdir()
        run_directory.mkdir()
        shutil.copyfile(SANOID_DEFAULTS, config_directory / "sanoid.defaults.conf")
        (config_directory / "sanoid.conf").write_text(config_text, encoding="utf-8")
        status, output = await async_run_command(
            uid,
            [
                sanoid,
                f"--configdir={config_directory}",
                f"--cache-dir={cache_directory}",
                f"--run-dir={run_directory}",
                "--take-snapshots",
                "--readonly",
            ],
            timeout=60,
        )
    if status != 0:
        detail = output[-4000:] if output else f"exit status {status}"
        raise ValueError(f"Sanoid rejected the policy configuration: {detail}")


async def read_sanoid_config(uid: int) -> dict[str, Any]:
    try:
        contents = SANOID_CONFIG.read_text(encoding="utf-8")
    except FileNotFoundError:
        contents = ""
    parser = _parse_config(contents)
    _, default_options, default_templates = _read_sanoid_defaults()
    template_names = set(default_templates)
    template_names.update(
        section.removeprefix("template_")
        for section in parser.sections()
        if section.startswith("template_")
    )
    sections = [
        {
            "name": section,
            "options": dict(parser.items(section, raw=True)),
        }
        for section in parser.sections()
    ]
    status, _ = await async_run_command(
        uid,
        [SYSTEMCTL, "is-active", "--quiet", "sanoid.timer"],
        timeout=10,
    )
    return {
        "config": contents,
        "sections": sections,
        "option_names": sorted(default_options),
        "defaults": default_options,
        "template_names": sorted(template_names),
        "default_template_names": sorted(default_templates),
        "timer_active": status == 0,
    }


async def save_sanoid_config(uid: int, policy: Any) -> dict[str, bool]:
    config_text = _serialize_sections(policy) if isinstance(policy, list) else policy
    _parse_config(config_text)
    SANOID_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with SANOID_LOCK.open("a", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            await _validate_with_sanoid(uid, config_text)
            _atomic_write(SANOID_CONFIG, config_text)
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)
    return {"saved": True}
