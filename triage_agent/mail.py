"""Outlook ile özet mail: klasik Outlook'u COM (pywin32) üzerinden kullanır.

Gönderen, kullanıcının Outlook hesabıdır; şifre ya da SMTP ayarı yoktur.
Yeni Outlook (olk.exe) COM desteklemez, klasik Outlook gerekir.
"""
from __future__ import annotations

import re
import sys
import tempfile
from html import escape
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .config import Settings
from .redact import redact

if TYPE_CHECKING:
    from .agent import TriageResult

OL_MAIL_ITEM = 0  # OlItemType.olMailItem
_SEV = {"dusuk": ("#2e7d32", "Düşük"), "orta": ("#b26a00", "Orta"), "yuksek": ("#c62828", "Yüksek"), "kritik": ("#8e0000", "Kritik")}


class MailError(RuntimeError):
    """Kullanıcıya gösterilecek, ne yapılacağını söyleyen mail hatası."""


# ---------- içerik ----------
def _t(value: Any) -> str:
    """Önce maskele, sonra HTML kaçışla (tersi sırada maskeleme etiketleri bozabilir)."""
    return escape(redact(str(value if value is not None else ""))).replace("\n", "<br>")


def _card(r: "TriageResult") -> str:
    d = r.diagnosis
    color, sev = _SEV.get(d.get("severity", "orta"), _SEV["orta"])
    retry = "Evet, geçici hata" if d.get("retry_recommended") else "Hayır, önce düzeltme gerekli"
    h = 'style="font-family:Segoe UI,Arial,sans-serif;font-size:14px;font-weight:bold;color:#1f2937;padding:12px 16px 2px 16px;"'
    c = 'style="font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#1f2937;line-height:20px;padding:2px 16px 4px 16px;"'
    mono = 'style="font-family:Consolas,monospace;font-size:12px;color:#1f2937;padding:8px;"'
    row = lambda title, body: f"<tr><td {h}>{title}</td></tr><tr><td {c}>{body}</td></tr>"  # noqa: E731
    evidence = "<br>".join(_t(e) for e in d.get("evidence", [])) or "-"
    steps = "<br>".join(f"{i}. {_t(s)}" for i, s in enumerate(d.get("suggested_fix", []), 1)) or "-"
    notes = [_t(d[k]) for k in ("evidence_note", "context_note") if d.get(k)]
    if r.reused_from:
        notes.append(f"Tekrar eden hata: #{r.reused_from} teşhisi kullanıldı.")
    try:
        confidence = f"%{round(float(d.get('confidence', 0)) * 100)}"
    except (TypeError, ValueError):
        confidence = "-"
    meta = f"{sev} önem &nbsp;|&nbsp; {_t(d.get('category'))} &nbsp;|&nbsp; güven {confidence} &nbsp;|&nbsp; {_t(r.ref.run_id)} (deneme {r.ref.try_number})"
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="border:1px solid #d1d5db;border-collapse:collapse;">'
        f'<tr><td bgcolor="{color}" style="background-color:{color};color:#ffffff;font-family:Segoe UI,Arial,sans-serif;font-size:16px;font-weight:bold;padding:10px 16px;">'
        f"{_t(r.ref.dag_id)}.{_t(r.ref.task_id)}</td></tr>"
        f'<tr><td style="font-family:Segoe UI,Arial,sans-serif;font-size:12px;color:#4b5563;padding:8px 16px 0 16px;">{meta}</td></tr>'
        + row("Özet", _t(d.get("summary")))
        + row("Kök neden", _t(d.get("root_cause")))
        + row("Kanıt (log)", f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr><td bgcolor="#f3f4f6" {mono}>{evidence}</td></tr></table>')
        + row("Çözüm adımları", steps)
        + row("Yeniden denensin mi?", retry)
        + (row("Uyarı", "<br>".join(notes)) if notes else "")
        + '<tr><td style="padding:4px;font-size:4px;">&nbsp;</td></tr></table><br>'
    )


def build_summary(results: list["TriageResult"], settings: Settings, failures: list[tuple[str, str]] | None = None,
                  prefix: str = "") -> tuple[str, str, list[tuple[str, str]]]:
    """(konu, html, ekler). failures: teşhis edilemeyen hatalar (ad, sebep)."""
    failures = failures or []
    subject = f"{prefix}[Airflow] " + (f"{len(results)} hata teşhis edildi" if results else f"{len(failures)} hata teşhis edilemedi")
    font = "font-family:Segoe UI,Arial,sans-serif;"
    failed = "".join(f"<br>&#8226; {_t(name)}: {_t(why)}" for name, why in failures)
    html = (
        '<html><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8"></head><body style="margin:0;padding:16px;background-color:#ffffff;">'
        '<table role="presentation" width="680" cellpadding="0" cellspacing="0" border="0"><tr><td>'
        f'<p style="{font}font-size:18px;font-weight:bold;color:#1f2937;margin:0 0 12px 0;">{_t(subject)}</p>'
        + "".join(_card(r) for r in results)
        + (f'<p style="{font}font-size:14px;color:#8e0000;"><b>Teşhis edilemeyenler</b>{failed}</p>' if failures else "")
        + f'<p style="{font}font-size:12px;color:#6b7280;">Airflow Hata Teşhis Agent\'ı tarafından üretildi. Öneriler yapay zeka çıktısıdır; '
        "uygulamadan önce kontrol edin. Agent Airflow'da hiçbir şeyi değiştirmez.</p></td></tr></table></body></html>"
    )
    attachments = []
    if settings.mail_include_log:
        for i, r in enumerate(results, 1):
            name = re.sub(r"[^\w.-]+", "_", f"{i:02d}_{r.ref.dag_id}.{r.ref.task_id}")[:120]
            attachments.append((name + ".log", redact(r.log_tail)))
    return subject, html, attachments


# ---------- gönderim ----------
def _com():
    if sys.platform != "win32":
        raise MailError("Outlook kanalı yalnızca Windows'ta çalışır.")
    try:
        import pythoncom
        import win32com.client
    except ImportError:
        raise MailError("pywin32 yüklü değil: pip install -r requirements.txt") from None
    return pythoncom, win32com.client


def _has_profile() -> bool:
    """Klasik Outlook'ta kurulu bir hesap profili var mı? (Outlook'u açmadan bakar)"""
    import winreg

    for version in ("16.0", "15.0"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\Office\{version}\Outlook\Profiles") as k:
                if winreg.QueryInfoKey(k)[0] > 0:
                    return True
        except OSError:
            continue
    return False


def _installed() -> bool:
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "Outlook.Application"))
        return True
    except OSError:
        return False


def outlook_ready() -> None:
    """Gönderim mümkün değilse sebebini söyleyen MailError fırlatır. Outlook'u başlatmaz."""
    _com()
    if not _installed():
        raise MailError("Klasik Outlook bulunamadı. Yeni Outlook bu yöntemi desteklemez.")
    if not _has_profile():
        raise MailError("Klasik Outlook'ta hesap yok. Klasik Outlook'u bir kez açıp şirket hesabınızı ekleyin "
                        "(yeni Outlook'taki oturum yeterli değil).")


def deliver(to: str, subject: str, html: str, attachments: list[tuple[str, str]]) -> None:
    """Maili Outlook'a teslim eder. Karşıya ulaşması Outlook'un gönder/al işlemine bağlıdır."""
    recipients = "; ".join(a.strip() for a in re.split(r"[;,]", to) if a.strip())
    if not recipients:
        raise MailError("MAIL_TO boş. Alıcıyı .env dosyasına yazın.")
    outlook_ready()
    pythoncom, client = _com()
    pythoncom.CoInitialize()  # COM her thread'de ayrıca başlatılmalı
    app = item = None
    try:
        with tempfile.TemporaryDirectory(prefix="triage_mail_") as tmp:
            app = client.Dispatch("Outlook.Application")
            item = app.CreateItem(OL_MAIL_ITEM)
            item.To = recipients
            item.Subject = subject
            item.HTMLBody = html
            for name, text in attachments:
                path = Path(tmp) / name
                path.write_text(text, encoding="utf-8")
                item.Attachments.Add(str(path))
            if not item.Recipients.ResolveAll():
                raise MailError("Alıcı adresi çözülemedi; MAIL_TO değerini kontrol edin. Mail gönderilmedi.")
            item.Send()
    except MailError:
        raise
    except Exception as e:
        raise MailError(f"Outlook hatası ({type(e).__name__}): {redact(str(e))}. Klasik Outlook açık ve oturum açılmış olmalı; "
                        "Outlook ile bu program aynı yetkiyle (ikisi de normal kullanıcı) çalışmalı.") from e
    finally:
        app = item = None  # COM nesneleri CoUninitialize'dan önce bırakılmalı
        pythoncom.CoUninitialize()


def send_summary(results: list["TriageResult"], settings: Settings, failures: list[tuple[str, str]] | None = None) -> None:
    deliver(settings.mail_to, *build_summary(results, settings, failures))


# ---------- mail-test ----------
def sample_results(settings: Settings) -> list["TriageResult"]:
    """Demo loglarından, LLM çağırmadan hazırlanmış örnek teşhisler."""
    from .agent import TriageResult
    from .service import demo_airflow
    from .tools import Toolbox

    mock = demo_airflow()
    samples = {
        "eksik_kolon": {
            "category": "kod_hatasi", "severity": "yuksek", "confidence": 0.95, "retry_recommended": False,
            "summary": "stg.invoices tablosunda cost_center_cd kolonu yok.",
            "root_cause": "Kaynak tabloda kolon adı değişmiş; SQL eski adı (cost_center_cd) kullanıyor. Log, cost_center_code adını öneriyor.",
            "evidence": ["psycopg2.errors.UndefinedColumn: column s.cost_center_cd does not exist"],
            "suggested_fix": ["stg.invoices tablosunun güncel kolonlarını kontrol edin.", "SQL'de cost_center_cd yerine cost_center_code kullanın."],
        },
        "trino_baglanti": {
            "category": "kaynak_sistem", "severity": "orta", "confidence": 0.85, "retry_recommended": True,
            "summary": "Trino coordinator bağlantıyı reddetti.",
            "root_cause": "Task çalıştığı sırada Trino erişilemezdi. Aynı task geçmişte aralıklı olarak bu hatayı alıp sonra başarılı olmuş.",
            "evidence": ["requests.exceptions.ConnectionError: HTTPConnectionPool(host='trino-coordinator', port=8080)"],
            "suggested_fix": ["Trino'nun ayakta olduğunu kontrol edin.", "Ayaktaysa task'ı yeniden çalıştırın."],
        },
    }
    out = []
    for name, diag in samples.items():
        ref = mock.ref_for(name)
        tail = Toolbox(mock, None, ref).log_tail(settings.log_tail_lines)  # type: ignore[arg-type]
        out.append(TriageResult(ref, diag, "", log_tail=tail))
    return out


def send_test(settings: Settings) -> None:
    deliver(settings.mail_to, *build_summary(sample_results(settings), settings, prefix="[TEST] "))
