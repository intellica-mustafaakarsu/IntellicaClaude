import time
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import triage_agent.mail as mail
import triage_agent.service as sv
from tests.test_agent import DIAG
from triage_agent.providers.scripted import ScriptedProvider

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def at(monkeypatch, tmp_path):
    monkeypatch.setenv("TRIAGE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sv, "make_llm", lambda s: ScriptedProvider([[("submit_diagnosis", DIAG)]]))
    monkeypatch.setattr(sv, "llm_status", lambda s: (True, "sahte"))
    monkeypatch.setattr(mail, "deliver", lambda *a: pytest.fail("demo modunda mail gönderilmemeli"))
    monkeypatch.setattr(sv, "connect_airflow", lambda s: (_ for _ in ()).throw(sv.ServiceError("Kayıtlı Airflow şifresi yok.")))
    return AppTest.from_file(APP, default_timeout=20).run()


def button(at, label):
    return next(b for b in at.button if b.label == label)


def test_demo_flow_with_mail_preview(at, tmp_path):
    assert not at.exception
    button(at, "Hataları listele").click().run()
    assert any("4 hata bulundu" in h.value for h in at.subheader)
    assert button(at, "Teşhis et").disabled  # seçim yok
    at.checkbox(key="select_all").check().run()
    at.checkbox(key="mail").check().run()
    button(at, "Teşhis et").click().run()
    for _ in range(50):
        if any("Teşhis raporları" in h.value for h in at.subheader):
            break
        time.sleep(0.1)
        at.run()
    assert not at.exception
    assert sum("daily_finance_load." in m.value and m.value.startswith("####") for m in at.markdown) == 4
    assert not any("None" in m.value for m in at.markdown)
    assert any(m.label == "Önem" and "Yüksek" in m.value for m in at.metric)
    assert any("mail gönderilmedi" in i.value for i in at.info)
    assert any("[Airflow] 4 hata teşhis edildi" in t.value for t in at.text)
    assert (tmp_path / "demo" / "incidents.sqlite").exists() and not (tmp_path / "incidents.sqlite").exists()


def test_single_dag_filter(at):
    at.radio(key="scope").set_value("Tek DAG").run()
    assert button(at, "Hataları listele").disabled
    assert at.selectbox(key="dag").options == ["daily_finance_load"]
    at.selectbox(key="dag").select("daily_finance_load").run()
    assert not button(at, "Hataları listele").disabled


def test_real_mode_without_password_shows_help(at):
    at.radio(key="mode").set_value(sv_real()).run()
    assert not at.exception
    button(at, "Hataları listele").click().run()
    assert any("şifresi yok" in e.value for e in at.error)


def sv_real():
    return "Gerçek Airflow"
