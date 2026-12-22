import common


def test_dotenv_reads_plain_and_quoted_values_and_skips_comments(tmp_path):
    f = tmp_path / ".env"
    f.write_text('# private\nJEV_KEY="abc"\nexport CLAUDE_MODEL=claude-sonnet-5\n\nBROKEN LINE\nEMPTY=\n')
    assert common.dotenv(str(f)) == {"JEV_KEY": "abc", "CLAUDE_MODEL": "claude-sonnet-5", "EMPTY": ""}


def test_only_claude_settings_reach_the_background_claude(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("CLAUDE_CODE_USE_FOUNDRY=1\nANTHROPIC_FOUNDRY_RESOURCE=res\nJEV_KEY=secret\n")
    monkeypatch.setattr(common, "ENV_FILE", str(f))
    monkeypatch.setattr(common.dotenv, "__defaults__", (str(f),))
    monkeypatch.setenv("CLAUDE_CODE_USE_FOUNDRY", "0")
    env = common.claude_env()
    assert env["CLAUDE_CODE_USE_FOUNDRY"] == "1" and env["ANTHROPIC_FOUNDRY_RESOURCE"] == "res"  # .env wins
    assert "JEV_KEY" not in env or env["JEV_KEY"] != "secret"


def use_env_file(tmp_path, monkeypatch, text):
    f = tmp_path / ".env"
    f.write_text(text)
    monkeypatch.setattr(common, "ENV_FILE", str(f))
    monkeypatch.setattr(common.dotenv, "__defaults__", (str(f),))


def test_effort_defaults_to_low_and_ignores_the_claude_apps_own_variable(tmp_path, monkeypatch):
    use_env_file(tmp_path, monkeypatch, "")
    monkeypatch.delenv("SORTER_EFFORT", raising=False)
    monkeypatch.setenv("CLAUDE_EFFORT", "high")  # set by the Claude app for its own sessions
    assert common.claude_effort() == "low"


def test_effort_comes_from_env_file(tmp_path, monkeypatch):
    use_env_file(tmp_path, monkeypatch, "SORTER_EFFORT=medium\n")
    monkeypatch.delenv("SORTER_EFFORT", raising=False)
    assert common.claude_effort() == "medium"


def test_unknown_effort_fails_loudly(tmp_path, monkeypatch):
    use_env_file(tmp_path, monkeypatch, "SORTER_EFFORT=fast\n")
    monkeypatch.delenv("SORTER_EFFORT", raising=False)
    import pytest
    with pytest.raises(ValueError, match="SORTER_EFFORT must be one of"):
        common.claude_effort()


def test_effort_variable_that_would_override_the_flag_is_dropped(tmp_path, monkeypatch):
    use_env_file(tmp_path, monkeypatch, "CLAUDE_CODE_EFFORT_LEVEL=max\n")
    monkeypatch.setenv("CLAUDE_CODE_EFFORT_LEVEL", "high")
    assert "CLAUDE_CODE_EFFORT_LEVEL" not in common.claude_env()


def test_usage_lines_match_their_schema(tmp_path, monkeypatch):
    import json, os
    import jsonschema
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    schema = json.load(open(os.path.join(root, "schemas", "claude-usage.v1.schema.json")))
    for line in open(os.path.join(root, "schemas", "examples", "claude-usage.v1.jsonl")):
        jsonschema.validate(json.loads(line), schema)
    log = tmp_path / "claude-usage.jsonl"
    monkeypatch.setattr(common, "USAGE_LOG", str(log))
    common.record_usage("label_claude", "claude-opus-5-5", "low", 3, 200, 96000, 0.41999, 139.6)
    line = json.loads(log.read_text())
    jsonschema.validate(line, schema)
    assert (line["calls"], line["files"], line["cost_usd"], line["seconds"]) == (3, 200, 0.42, 140)
