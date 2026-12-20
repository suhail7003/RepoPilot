from api.config import read_settings

def test_dotenv_and_environment_precedence(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    path = tmp_path / ".env"
    path.write_text('# comment\nANTHROPIC_API_KEY="test-key"\nANTHROPIC_MODEL=claude-haiku-5-5\nUNKNOWN=ignored\n', encoding="utf-8")
    assert read_settings(path)["ANTHROPIC_API_KEY"] == "test-key"
    assert read_settings(path)["ANTHROPIC_MODEL"] == "claude-haiku-5-5"
    assert "UNKNOWN" not in read_settings(path)
    monkeypatch.setenv("ANTHROPIC_MODEL", "another-model")
    assert read_settings(path)["ANTHROPIC_MODEL"] == "another-model"

def test_default_model_when_no_dotenv(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    assert read_settings(tmp_path / "missing")["ANTHROPIC_MODEL"] == "claude-haiku-5-5"
