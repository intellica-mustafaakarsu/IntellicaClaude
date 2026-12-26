"""CLI ve arayüzün ortak kullandığı akış: bağlanma, durum kontrolü, toplu teşhis, otomatik izleme.

Buradaki hiçbir fonksiyon kullanıcıya soru sormaz ya da programı kapatmaz; sorun olursa ServiceError fırlatır.
"""
from __future__ import annotations

import json
import os
import statistics
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import requests

from .agent import TriageResult, triage
from .airflow_client import AirflowClient, AirflowLike, MockAirflowClient, TaskRef
from .config import Settings
from .credentials import find_password
from .mail import MailError, outlook_ready, send_summary
from .memory import IncidentMemory
from .providers import Provider, make_provider
from .redact import redact

ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = ROOT / "demo" / "scenarios"


class ServiceError(RuntimeError):
    """Kullanıcıya olduğu gibi gösterilebilecek hata."""


# ---------- bağlantılar ----------
def make_llm(s: Settings) -> Provider:
    key = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}.get(s.llm_provider)
    if key and not os.environ.get(key):
        raise ServiceError(f"{key} tanımlı değil. .env dosyasına ekleyin (bkz. .env.example).")
    return make_provider(s.llm_provider, s.llm_model, s.llm_max_tokens, s.llm_base_url)


def connect_airflow(s: Settings) -> AirflowClient:
    if not s.airflow_user:
        raise ServiceError("AIRFLOW_USER tanımlı değil. .env dosyasına kullanıcı adınızı yazın.")
    pw = find_password(s.airflow_user, s.airflow_url)
    if not pw:
        raise ServiceError("Kayıtlı Airflow şifresi yok. Terminalde bir kez çalıştırın: python -m triage_agent sifre-kaydet")
    return AirflowClient(s.airflow_url, s.airflow_user, pw, s.airflow_api_version, s.airflow_verify_ssl)


def demo_airflow() -> MockAirflowClient:
    return MockAirflowClient(DEMO_DIR)


def demo_settings(s: Settings) -> Settings:
    """Demo ayrı klasör ve veritabanı kullanır; gerçek kayıtlar demoda görünmez, demo kayıtları gerçeğe karışmaz."""
    d = replace(s, data_dir=s.data_dir / "demo", airflow_url="mock://demo", notify_channels=[])
    d.ensure_dirs()
    return d


def explain(e: Exception) -> str:
    """İstisnayı kısa, Türkçe ve maskelenmiş bir cümleye çevirir."""
    if isinstance(e, (ServiceError, MailError)):
        return str(e)
    if isinstance(e, requests.HTTPError) and e.response is not None:
        code = e.response.status_code
        return {401: "Airflow kullanıcı adı ya da şifresi kabul edilmedi (401).",
                403: "Airflow hesabınızın bu veriyi okuma yetkisi yok (403).",
                404: "Airflow bu kaydı bulamadı (404); AIRFLOW_API_VERSION ayarını da kontrol edin."}.get(code, f"Airflow {code} hatası döndürdü.")
    if isinstance(e, requests.Timeout):
        return "Airflow zamanında yanıt vermedi."
    if isinstance(e, requests.ConnectionError):
        return "Airflow'a ulaşılamadı. Adresi ve ağ/VPN bağlantısını kontrol edin."
    if type(e).__name__ in ("APIConnectionError", "APITimeoutError"):
        return "Dil modeline ulaşılamadı. Ollama açık mı?"
    return redact(f"{type(e).__name__}: {e}")[:300]


# ---------- durum ----------
def airflow_status(s: Settings) -> tuple[bool, str]:
    try:
        af = connect_airflow(s)
        db = af.health().get("metadatabase", {}).get("status", "?")
        af._get("/dags", limit=1)  # /health kimlik istemez; hesabı da doğrula
        return db == "healthy", f"Bağlı ({af.api_version})" if db == "healthy" else f"Metadata veritabanı: {db}"
    except Exception as e:
        return False, explain(e)


def llm_status(s: Settings) -> tuple[bool, str]:
    if s.llm_provider != "openai" or "11434" not in s.llm_base_url:
        return True, f"{s.llm_provider}: {s.llm_model}"
    base = s.llm_base_url.rstrip("/").removesuffix("/v1")
    try:
        r = requests.get(f"{base}/api/tags", timeout=5)
        r.raise_for_status()
        names = {m["name"] for m in r.json().get("models", [])}
    except Exception:
        return False, "Ollama çalışmıyor. Ollama'yı başlatın."
    wanted = s.llm_model if ":" in s.llm_model else s.llm_model + ":latest"
    return (True, s.llm_model) if wanted in names else (False, f"{s.llm_model} yüklü değil: ollama pull {s.llm_model}")


def outlook_status(s: Settings) -> tuple[bool, str]:
    try:
        outlook_ready()
    except MailError as e:
        return False, str(e)
    return (True, "Hazır") if s.mail_to.strip() else (False, "MAIL_TO boş (.env).")


def estimate_seconds(s: Settings) -> float | None:
    """Teşhis başına tahmini süre: bu moddaki son 20 teşhisin ortancası, yoksa son tam eval'in ortalaması."""
    times = []
    for f in sorted((s.data_dir / "traces").glob("*.jsonl"), reverse=True)[:20]:
        for ev in read_trace(f):
            if ev.get("kind") == "end" and ev.get("sure_s") is not None:
                times.append(float(ev["sure_s"]))
    if times:
        return statistics.median(times)
    report = latest_eval()
    return report["ozet"]["ortalama_sure_s"] if report else None


def read_trace(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue  # yazılmakta olan yarım satır
    return out


def latest_eval() -> dict | None:
    from .evaluation import RESULTS_DIR, load_cases

    total = len(load_cases())
    for f in sorted(RESULTS_DIR.glob("*.json"), reverse=True):
        try:
            rep = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if len(rep.get("vakalar", [])) == total:  # kısmi ya da süren ölçümü gösterme
            return rep
    return None


# ---------- toplu teşhis ----------
@dataclass
class Item:
    ref: TaskRef
    state: str = "bekliyor"  # bekliyor | calisiyor | bitti | hata
    result: TriageResult | None = None
    error: str = ""


@dataclass
class Batch:
    """Arka planda çalışan teşhis işi. Arayüz yalnızca okur."""
    items: list[Item]
    mail: bool = False
    mail_note: str = ""
    mail_ok: bool | None = None
    done: bool = False
    started: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def results(self) -> list[TriageResult]:
        return [i.result for i in self.items if i.result]

    @property
    def failures(self) -> list[tuple[str, str]]:
        return [(f"{i.ref.dag_id}.{i.ref.task_id}", i.error) for i in self.items if i.state == "hata"]


def run_batch(batch: Batch, connect: Callable[[], AirflowLike], s: Settings, force: bool = False) -> None:
    """Hataları sırayla teşhis eder; biri başarısız olursa diğerleri sürer."""
    try:
        af, mem = connect(), None
        s.ensure_dirs()
        mem = IncidentMemory(s.db_path)  # SQLite bağlantısı kullanan thread'de açılmalı
        try:
            for item in batch.items:
                item.state = "calisiyor"
                try:
                    item.result = triage(item.ref, af, mem, make_llm(s), s, force=force)
                    item.state = "bitti"
                except Exception as e:
                    item.state, item.error = "hata", explain(e)
        finally:
            mem.db.close()
        if batch.mail and batch.results:
            try:
                send_summary(batch.results, s, batch.failures)
                batch.mail_ok, batch.mail_note = True, "Özet mail Outlook'a teslim edildi."
            except Exception as e:
                batch.mail_ok, batch.mail_note = False, f"Mail gönderilemedi: {explain(e)}"
    except Exception as e:
        for item in batch.items:
            if item.state in ("bekliyor", "calisiyor"):
                item.state, item.error = "hata", explain(e)
    finally:
        batch.done = True


# ---------- otomatik izleme ----------
MAX_ATTEMPTS = 3
WATCH_WINDOW = timedelta(hours=24)


class Watcher:
    """Yeni hataları teşhis edip mail atar. İşlenenler SQLite'ta tutulur; yeniden başlatınca tekrar mail gitmez."""

    def __init__(self, s: Settings):
        s.ensure_dirs()
        self.s = s
        self.mem = IncidentMemory(s.db_path)
        self.mem.db.execute("""CREATE TABLE IF NOT EXISTS watch_seen (
            key TEXT PRIMARY KEY, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL)""")

    def _mark(self, ref: TaskRef, status: str, attempts: int = 0) -> None:
        self.mem.db.execute("INSERT OR REPLACE INTO watch_seen VALUES (?,?,?,?)",
                            (ref.key(), status, attempts, datetime.now(timezone.utc).isoformat()))
        self.mem.db.commit()

    def _get(self, ref: TaskRef) -> tuple[str, int]:
        row = self.mem.db.execute("SELECT status, attempts FROM watch_seen WHERE key=?", (ref.key(),)).fetchone()
        return (row["status"], row["attempts"]) if row else ("yeni", 0)

    def close(self) -> None:
        self.mem.db.close()

    def _failures(self, af: AirflowLike, dag_id: str | None) -> list[TaskRef]:
        return af.list_failed_task_instances(datetime.now(timezone.utc) - WATCH_WINDOW, None, dag_id)

    def baseline(self, af: AirflowLike, dag_id: str | None = None) -> int:
        """İzleme açıldığında var olan hataları 'görüldü' say; yalnızca sonrakiler işlenir."""
        new = [r for r in self._failures(af, dag_id) if self._get(r)[0] == "yeni"]
        for ref in new:
            self._mark(ref, "atlandi")
        return len(new)

    def poll(self, af: AirflowLike, dag_id: str | None = None) -> dict:
        """Bir tur. Dönen: teşhis sonuçları, teşhis edilemeyenler ve mail durumu."""
        results: list[TriageResult] = []
        failures: list[tuple[str, str]] = []
        mailed: list[tuple[TaskRef, int]] = []
        for ref in self._failures(af, dag_id):
            status, attempts = self._get(ref)
            if status not in ("yeni", "teshis_bekliyor", "mail_bekliyor"):
                continue
            try:
                r = triage(ref, af, self.mem, make_llm(self.s), self.s)
            except Exception as e:
                attempts += 1
                if attempts < MAX_ATTEMPTS:
                    self._mark(ref, "teshis_bekliyor", attempts)
                else:  # vazgeç ama sessiz kalma: kullanıcı hatadan haberdar olsun
                    failures.append((f"{ref.dag_id}.{ref.task_id}", explain(e)))
                    mailed.append((ref, attempts))
                continue
            if r.reused_from and status != "mail_bekliyor":
                self._mark(ref, "tekrar")  # aynı hata yakın zamanda bildirildi; mail yağmuru olmasın
                continue
            results.append(r)
            mailed.append((ref, attempts if status == "mail_bekliyor" else 0))
        note = ""
        if mailed:
            try:
                send_summary(results, self.s, failures)
                note = "Özet mail Outlook'a teslim edildi."
                for ref, _ in mailed:
                    self._mark(ref, "tamam")
            except Exception as e:
                note = f"Mail gönderilemedi: {explain(e)}"
                for ref, n in mailed:
                    self._mark(ref, "mail_bekliyor" if n + 1 < MAX_ATTEMPTS else "mail_basarisiz", n + 1)
        return {"results": results, "failures": failures, "note": note, "at": datetime.now()}
