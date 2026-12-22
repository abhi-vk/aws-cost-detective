import os

from detective import dotenv


def test_loads_values_and_skips_comments(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text('# comment\nLLM_MODEL="some-model"\nLLM_API_KEY=\n', encoding="utf-8")

    dotenv.load(str(env))

    assert os.environ["LLM_MODEL"] == "some-model"
    assert "LLM_API_KEY" not in os.environ  # empty value = not configured


def test_existing_variable_is_not_overridden(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "from-ci-secret")
    env = tmp_path / ".env"
    env.write_text("LLM_API_KEY=from-file\n", encoding="utf-8")

    dotenv.load(str(env))

    assert os.environ["LLM_API_KEY"] == "from-ci-secret"


def test_missing_file_is_fine(tmp_path):
    dotenv.load(str(tmp_path / "nope.env"))  # no error
