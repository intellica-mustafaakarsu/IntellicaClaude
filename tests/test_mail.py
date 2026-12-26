import sys
from types import SimpleNamespace

import pytest

import triage_agent.__main__ as cli
import triage_agent.mail as mail
import triage_agent.notify as notify
from tests.test_agent import DIAG
from triage_agent.agent import TriageResult
from triage_agent.airflow_client import TaskRef
from triage_agent.config import Settings


@pytest.fixture
def outlook(monkeypatch):
    """win32com yerine geçen sahte Outlook."""
    box = SimpleNamespace(sent=[], events=[], resolve=True, error=None)

    class Item:
        def __init__(self):
            self.files = []
            self.Attachments = SimpleNamespace(Add=lambda p: self.files.append((p, open(p, encoding="utf-8").read())))
            self.Recipients = SimpleNamespace(ResolveAll=lambda: box.resolve)

        def Send(self):
            if box.error:
                raise box.error
            box.sent.append(self)

    app = SimpleNamespace(CreateItem=lambda kind: box.events.append(("item", kind)) or Item())
    com = SimpleNamespace(CoInitialize=lambda: box.events.append("init"), CoUninitialize=lambda: box.events.append("uninit"))
    monkeypatch.setattr(mail, "_com", lambda: (com, SimpleNamespace(Dispatch=lambda n: box.events.append(n) or app)))
    monkeypatch.setattr(mail, "_installed", lambda: True)
    monkeypatch.setattr(mail, "_has_profile", lambda: True)
    return box


@pytest.fixture
def s(tmp_path):
    s = Settings()
    s.data_dir, s.mail_to, s.mail_include_log, s.notify_channels = tmp_path, "ornek@example.com, iki@example.com", False, ["file", "outlook"]
    s.ensure_dirs()
    return s


def result(i=1, **diag):
    return TriageResult(TaskRef("daily_finance_load", "run", f"task_{i}"), {**DIAG, **diag}, "imza", incident_id=i, log_tail="satır\npassword=***")


def test_one_summary_mail_for_all(outlook, s):
    done = notify.send_all([result(1), result(2), result(3)], s)
    assert len(outlook.sent) == 1 and done.count("outlook") == 1
    m = outlook.sent[0]
    assert m.Subject == "[Airflow] 3 hata teşhis edildi" and m.To == "ornek@example.com; iki@example.com"
    for text in ("task_1", "task_3", "Kök neden", "Kanıt", "Çözüm adımları", "Hayır, önce düzeltme gerekli"):
        assert text in m.HTMLBody
    assert m.files == [] and outlook.events == ["init", "Outlook.Application", ("item", 0), "uninit"]


def test_html_escaped_and_redacted(outlook, s):
    notify.send_all([result(root_cause="<script>x</script> postgresql://etl:Ornek!Sifre1@db", evidence=["a < b & c"])], s)
    html = outlook.sent[0].HTMLBody
    assert "<script>" not in html and "&lt;script&gt;" in html and "a &lt; b &amp; c" in html and "Ornek!Sifre1" not in html


def test_log_attachments(outlook, s):
    s.mail_include_log = True
    r = result()
    r.log_tail = "token=cokgizli123 bitti"
    notify.send_all([r, result(2)], s)
    files = outlook.sent[0].files
    assert [f[0].endswith(".log") for f in files] == [True, True] and "cokgizli123" not in files[0][1]
    import os
    assert not os.path.exists(files[0][0])  # geçici dosya silindi


@pytest.mark.parametrize("breakage", ["send", "resolve", "to", "profile", "platform", "pywin32"])
def test_failures_do_not_stop_other_channels(outlook, s, monkeypatch, capsys, breakage):
    expect = {"send": "Outlook hatası", "resolve": "çözülemedi", "to": "MAIL_TO", "profile": "hesap yok",
              "platform": "yalnızca Windows", "pywin32": "pywin32 yüklü değil"}[breakage]
    if breakage == "send":
        outlook.error = RuntimeError("COM")
    elif breakage == "resolve":
        outlook.resolve = False
    elif breakage == "to":
        s.mail_to = " "
    elif breakage == "profile":
        monkeypatch.setattr(mail, "_has_profile", lambda: False)
    else:
        monkeypatch.setattr(mail, "_com", REAL_COM)
        if breakage == "platform":
            monkeypatch.setattr(mail.sys, "platform", "linux")
        else:
            monkeypatch.setattr(mail.sys, "platform", "win32")
            monkeypatch.setitem(sys.modules, "pythoncom", None)
    done = notify.send_all([result()], s)
    assert outlook.sent == [] and "outlook" not in done
    assert any(d.startswith("file:") for d in done)  # diğer kanal çalıştı
    assert expect in capsys.readouterr().out
    if breakage in ("send", "resolve"):
        assert outlook.events[-1] == "uninit"


REAL_COM = mail._com


def test_mail_test_command(outlook, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("TRIAGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MAIL_TO", "ornek@example.com")
    monkeypatch.setenv("MAIL_INCLUDE_LOG", "true")
    cli.main(["mail-test"])
    m = outlook.sent[0]
    assert m.Subject == "[TEST] [Airflow] 2 hata teşhis edildi" and len(m.files) == 2
    monkeypatch.setenv("MAIL_TO", "")
    with pytest.raises(SystemExit, match="MAIL_TO"):
        cli.main(["mail-test"])
