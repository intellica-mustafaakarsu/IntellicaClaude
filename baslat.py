"""Tek komutla kurulum ve başlatma:  python baslat.py

Sanal ortamı kurar, .env yoksa örnekten oluşturur, yerel modeli hazırlar ve arayüzü açar.
Tekrar çalıştırıldığında hazır olan adımları atlar. Yalnızca Python 3.11+ ve Ollama gerekir.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
BASE_MODEL, MODEL = "qwen2.5:7b", "qwen2.5:7b-16k"
OLLAMA = "http://localhost:11434"


def step(msg: str) -> None:
    print(f"▶ {msg}", flush=True)


def ensure_packages() -> None:
    req = ROOT / "requirements.txt"
    stamp, digest = VENV / ".kurulum", hashlib.sha256(req.read_bytes()).hexdigest()
    if PY.exists() and stamp.exists() and stamp.read_text() == digest:
        return
    if not PY.exists():
        step("Sanal ortam oluşturuluyor (.venv)")
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    step("Paketler kuruluyor (ilk seferde birkaç dakika sürebilir)")
    subprocess.run([str(PY), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", str(req)], check=True)
    stamp.write_text(digest)


def ensure_env() -> None:
    if not (ROOT / ".env").exists():
        step(".env oluşturuluyor (.env.example kopyası; demo modu için değişiklik gerekmez)")
        shutil.copy(ROOT / ".env.example", ROOT / ".env")


def configured_model() -> str | None:
    """.env'de yerel Ollama seçiliyse model adı, değilse None."""
    out = subprocess.run([str(PY), "-c", "from triage_agent.config import Settings as S; s=S(); "
                          "print(s.llm_model if s.llm_provider=='openai' and '11434' in s.llm_base_url else '')"],
                         cwd=ROOT, capture_output=True, text=True, check=True)
    return out.stdout.strip() or None


def ensure_model(model: str) -> None:
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=5) as r:
            names = {m["name"] for m in json.load(r).get("models", [])}
    except OSError:
        print("⚠ Ollama çalışmıyor. https://ollama.com adresinden kurup başlatın, sonra bu komutu yeniden çalıştırın.\n"
              "  Arayüz yine de açılıyor; teşhis dışındaki ekranlar kullanılabilir.")
        return
    if model in names or f"{model}:latest" in names:
        return
    exe = shutil.which("ollama")
    if model != MODEL or not exe:
        print(f"⚠ {model} yüklü değil. Terminalde: ollama pull {model}")
        return
    if BASE_MODEL not in names:
        step(f"{BASE_MODEL} indiriliyor (yaklaşık 4,7 GB, yalnızca bir kez)")
        subprocess.run([exe, "pull", BASE_MODEL], check=True)
    step(f"{MODEL} oluşturuluyor (16K bağlam)")
    with tempfile.TemporaryDirectory() as tmp:
        mf = Path(tmp) / "Modelfile"
        mf.write_text(f"FROM {BASE_MODEL}\nPARAMETER num_ctx 16384\n", encoding="utf-8")
        subprocess.run([exe, "create", MODEL, "-f", str(mf)], check=True)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if sys.version_info < (3, 11):
        sys.exit("Python 3.11 ya da üzeri gerekir.")
    try:
        ensure_packages()
        ensure_env()
        model = configured_model()
        if model:
            ensure_model(model)
    except subprocess.CalledProcessError as e:
        sys.exit(f"Kurulum adımı başarısız oldu (çıkış kodu {e.returncode}). Yukarıdaki mesaja bakın.")
    step("Arayüz açılıyor. Durdurmak için Ctrl+C.")
    try:
        sys.exit(subprocess.call([str(PY), "-m", "streamlit", "run", "app.py", *sys.argv[1:]], cwd=ROOT))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
