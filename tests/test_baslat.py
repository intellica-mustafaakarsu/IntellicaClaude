import hashlib

import pytest

import baslat


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(baslat, "ROOT", tmp_path)
    monkeypatch.setattr(baslat, "VENV", tmp_path / ".venv")
    monkeypatch.setattr(baslat, "PY", tmp_path / ".venv" / "python")
    monkeypatch.setattr(baslat, "OLLAMA", "http://localhost:1")  # kapalı port
    (tmp_path / "requirements.txt").write_text("x", encoding="utf-8")
    (tmp_path / ".env.example").write_text("MAIL_TO=\n", encoding="utf-8")
    return tmp_path


def test_env_created_once_and_never_overwritten(root):
    baslat.ensure_env()
    assert (root / ".env").read_text(encoding="utf-8") == "MAIL_TO=\n"
    (root / ".env").write_text("MAIL_TO=ornek@example.com", encoding="utf-8")
    baslat.ensure_env()
    assert "ornek@" in (root / ".env").read_text(encoding="utf-8")


def test_packages_skipped_when_unchanged(root, monkeypatch):
    (root / ".venv").mkdir()
    (root / ".venv" / "python").touch()
    (root / ".venv" / ".kurulum").write_text(hashlib.sha256(b"x").hexdigest())
    monkeypatch.setattr(baslat.subprocess, "run", lambda *a, **k: pytest.fail("yeniden kurulmamalı"))
    baslat.ensure_packages()


def test_ollama_down_is_explained_not_fatal(root, capsys):
    baslat.ensure_model(baslat.MODEL)
    assert "Ollama çalışmıyor" in capsys.readouterr().out
