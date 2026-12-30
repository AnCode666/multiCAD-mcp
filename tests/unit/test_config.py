"""Settings and log of the user."""

import json

import pytest

from multicad_mcp.core import ConfigError, config
from multicad_mcp.core.config import ConfigManager
from multicad_mcp.mcp_tools import helpers


@pytest.fixture
def load(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(ConfigManager, "_instance", None)
    monkeypatch.setattr(ConfigManager, "_config", None)

    def write(text):
        if text is not None:
            (tmp_path / "config.json").write_text(text, encoding="utf-8")
        return ConfigManager().config

    return write


def test_without_a_file_it_uses_the_defaults(load, tmp_path, monkeypatch):
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "config.json").write_text('{"cad": {}, "debug": true}')
    monkeypatch.chdir(tmp_path / "other")  # The one of another program
    settings = load(None)
    assert list(settings.cad) == ["autocad", "zwcad", "gcad", "bricscad"]
    assert not settings.debug and not settings.output.allow_arbitrary_paths


def test_a_file_only_changes_what_it_says(load):
    changes = {
        "logging_level": "DEBUG",
        "cad": {"autocad": {"startup_wait_time": 60}, "new": {"prog_id": "New.App"}},
        "output": {"allow_arbitrary_paths": True},
        "unknown": 1,
    }
    settings = load(json.dumps(changes))
    autocad = settings.cad["autocad"]
    assert (autocad.prog_id, autocad.startup_wait_time) == ("AutoCAD.Application", 60.0)
    assert settings.cad["new"].type == "NEW" and "bricscad" in settings.cad
    assert settings.output.allow_arbitrary_paths and settings.output.format == "dwg"
    assert (settings.logging_level, settings.dashboard.port) == ("DEBUG", 8888)


@pytest.mark.parametrize(
    "text",
    ["{", "[]", '{"output": 1}', '{"output": {"allow_arbitrary_paths": "false"}}'],
)
def test_a_wrong_file_is_an_error_that_names_it(load, text):
    with pytest.raises(ConfigError, match="config.json"):
        load(text)


def test_a_large_log_starts_again(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "USER_DIR", tmp_path)
    monkeypatch.setattr(helpers, "MAX_LOG_BYTES", 3)
    helpers._log_file().close()
    log = tmp_path / "logs" / "multicad_mcp.log"
    log.write_text("long")
    with log.open():  # Another server is using it
        helpers._log_file().close()
        assert log.read_text() == "long"
    helpers._log_file().close()
    assert log.read_text() == ""
    assert log.with_suffix(".old.log").read_text() == "long"
