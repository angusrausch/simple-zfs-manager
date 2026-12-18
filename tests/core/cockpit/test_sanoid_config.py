import asyncio
from unittest.mock import AsyncMock

import pytest

from app.core.cockpit import sanoid
from app.core.zfs import sanoid_config


DEFAULTS = """\
[template_default]
autosnap = yes
autoprune = yes
frequently = 0
hourly = 48
daily = 90
weekly = 8
monthly = 12
yearly = 2
recursive = yes
hourly_min = 0
daily_hour = 0
daily_min = 0
weekly_wday = 1
weekly_hour = 0
weekly_min = 0
monthly_mday = 1
monthly_hour = 0
monthly_min = 0
use_template =
path =
process_children_only =
skip_children =
pre_snapshot_script =
post_snapshot_script =
pre_pruning_script =
pruning_script =
script_timeout = 5
no_inconsistent_snapshot =
force_post_snapshot_script =
"""


def _set_defaults(tmp_path, monkeypatch):
    defaults = tmp_path / "sanoid.defaults.conf"
    defaults.write_text(DEFAULTS, encoding="utf-8")
    monkeypatch.setattr(sanoid_config, "SANOID_DEFAULTS", defaults)
    return defaults


def test_parser_accepts_native_options_templates_and_dataset_names(tmp_path, monkeypatch):
    _set_defaults(tmp_path, monkeypatch)
    config = """\
[template_hourly]
hourly = 24
autoprune = yes

[template_daily]
daily = 30

[tank/data]
use_template = hourly, daily
recursive = yes
"""
    parser = sanoid_config._parse_config(config)
    assert parser.get("tank/data", "use_template") == "hourly, daily"


def test_parser_rejects_unknown_sanoid_option(tmp_path, monkeypatch):
    _set_defaults(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="Unsupported Sanoid options"):
        sanoid_config._parse_config("[tank/data]\nnot_a_sanoid_option = yes\n")


def test_parser_rejects_unknown_template_reference(tmp_path, monkeypatch):
    _set_defaults(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="Unknown Sanoid template"):
        sanoid_config._parse_config("[tank/data]\nuse_template = missing\n")


def test_save_validates_before_atomic_config_write(tmp_path, monkeypatch):
    _set_defaults(tmp_path, monkeypatch)
    config_path = tmp_path / "sanoid.conf"
    lock_path = tmp_path / "save.lock"
    monkeypatch.setattr(sanoid_config, "SANOID_CONFIG", config_path)
    monkeypatch.setattr(sanoid_config, "SANOID_LOCK", lock_path)
    validate = AsyncMock()
    monkeypatch.setattr(sanoid_config, "_validate_with_sanoid", validate)

    result = asyncio.run(sanoid_config.save_sanoid_config(
        0,
        [{"name": "tank/data", "options": {"autosnap": "yes"}}],
    ))

    assert result == {"saved": True}
    assert config_path.read_text(encoding="utf-8") == "[tank/data]\nautosnap = yes\n"
    validate.assert_awaited_once()


def test_invalid_config_does_not_run_sanoid_or_write_file(tmp_path, monkeypatch):
    _set_defaults(tmp_path, monkeypatch)
    config_path = tmp_path / "sanoid.conf"
    lock_path = tmp_path / "save.lock"
    monkeypatch.setattr(sanoid_config, "SANOID_CONFIG", config_path)
    monkeypatch.setattr(sanoid_config, "SANOID_LOCK", lock_path)
    validate = AsyncMock()
    monkeypatch.setattr(sanoid_config, "_validate_with_sanoid", validate)

    with pytest.raises(ValueError, match="Unsupported Sanoid options"):
        asyncio.run(sanoid_config.save_sanoid_config(
            0,
            [{"name": "tank/data", "options": {"invalid": "yes"}}],
        ))

    assert not config_path.exists()
    validate.assert_not_awaited()


def test_read_returns_structured_sections_and_installed_option_schema(tmp_path, monkeypatch):
    _set_defaults(tmp_path, monkeypatch)
    config_path = tmp_path / "sanoid.conf"
    config_path.write_text("[template_daily]\ndaily = 14\n\n[tank/data]\nuse_template = daily\n", encoding="utf-8")
    monkeypatch.setattr(sanoid_config, "SANOID_CONFIG", config_path)
    monkeypatch.setattr(
        sanoid_config,
        "async_run_command",
        AsyncMock(return_value=(0, "")),
    )

    result = asyncio.run(sanoid_config.read_sanoid_config(0))

    assert result["timer_active"] is True
    assert result["sections"] == [
        {"name": "template_daily", "options": {"daily": "14"}},
        {"name": "tank/data", "options": {"use_template": "daily"}},
    ]
    assert "pre_pruning_script" in result["option_names"]
    assert result["defaults"]["hourly"] == "48"
    assert result["default_template_names"] == ["default"]


def test_structured_serializer_rejects_duplicate_sections_and_multiline_values():
    duplicate = [
        {"name": "tank/data", "options": {}},
        {"name": "tank/data", "options": {}},
    ]
    with pytest.raises(ValueError):
        sanoid_config._serialize_sections(duplicate)
    with pytest.raises(ValueError, match="Invalid option"):
        sanoid_config._serialize_sections([
            {"name": "tank/data", "options": {"pre_snapshot_script": "/bin/true\n[template_bad]"}},
        ])


def test_save_action_accepts_structured_policy_sections(monkeypatch):
    sections = [{"name": "tank/data", "options": {"hourly": "24"}}]
    save = AsyncMock(return_value={"saved": True})
    monkeypatch.setattr(sanoid, "save_sanoid_config", save)

    result = asyncio.run(sanoid.save_config(0, {"sections": sections}))

    assert result == {"saved": True}
    save.assert_awaited_once_with(0, sections)
