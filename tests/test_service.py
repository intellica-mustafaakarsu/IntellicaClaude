from datetime import datetime, timedelta, timezone

import pytest

import triage_agent.credentials as cred
import triage_agent.service as sv
from tests.test_agent import DIAG
from triage_agent.airflow_client import TaskRef
from triage_agent.config import Settings
from triage_agent.providers.scripted import ScriptedProvider


@pytest.fixture
def s(tmp_path):
    s = Settings()
    s.data_dir = tmp_path
    s.ensure_dirs()
    return s


@pytest.fixture
def llm(monkeypatch):
    state = {"ok": True, "calls": 0}

    def make(_):
        if not state["ok"]:
            raise sv.ServiceError("model yok")

        class Counting(ScriptedProvider):
            def step(self, *a, **kw):
                state["calls"] += 1  # gerçek model çağrısı
                return super().step(*a, **kw)
        return Counting([[("submit_diagnosis", DIAG)]])
    monkeypatch.setattr(sv, "make_llm", make)
    return state


@pytest.fixture
def mails(monkeypatch):
    box = {"sent": [], "ok": True}

    def send(results, settings, failures=None):
        if not box["ok"]:
            raise sv.MailError("Outlook kapalı")
        box["sent"].append(([r.ref.task_id for r in results], failures))
    monkeypatch.setattr(sv, "send_summary", send)
    return box


class FakeAirflow:
    """Demo verisini, sonradan yeni hata ekleyebilen bir Airflow gibi sunar."""

    def __init__(self):
        self.mock, self.refs = sv.demo_airflow(), []

    def add(self, name, run="run1"):
        r = self.mock.ref_for(name)
        self.refs.append(TaskRef(r.dag_id, run, r.task_id, r.try_number))

    def list_failed_task_instances(self, since, until=None, dag_id=None):
        return [r for r in self.refs if dag_id in (None, r.dag_id)]

    def __getattr__(self, name):
        return getattr(self.mock, name)


def test_mock_filters():
    m = sv.demo_airflow()
    old = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert len(m.list_failed_task_instances(old)) == 4 and m.list_dags() == ["daily_finance_load"]
    assert m.list_failed_task_instances(old, old + timedelta(days=1)) == []
    assert m.list_failed_task_instances(old, None, "yok") == []


def test_connect_never_prompts(s, monkeypatch):
    monkeypatch.delenv("AIRFLOW_PASSWORD", raising=False)
    monkeypatch.setattr(cred, "_keyring", lambda: None)
    monkeypatch.setattr(cred.getpass, "getpass", lambda *_: pytest.fail("arayüzde şifre sorulmamalı"))
    s.airflow_user = "kullanici"
    with pytest.raises(sv.ServiceError, match="sifre-kaydet"):
        sv.connect_airflow(s)


def test_batch_continues_after_error(s, llm, mails):
    m = sv.demo_airflow()
    bad = TaskRef("yok", "r", "t")
    b = sv.Batch([sv.Item(bad), sv.Item(m.ref_for("bellek"))], mail=True)
    sv.run_batch(b, lambda: m, s)
    assert b.done and [i.state for i in b.items] == ["hata", "bitti"] and b.mail_ok
    assert mails["sent"][0][0] == ["calc_headcount"] and mails["sent"][0][1][0][0] == "yok.t"
    assert b.results[0].log_tail
    assert sv.estimate_seconds(s) is not None

    def broken():
        raise sv.ServiceError("bağlantı yok")
    b2 = sv.Batch([sv.Item(bad)])
    sv.run_batch(b2, broken, s)
    assert b2.done and b2.items[0].error == "bağlantı yok"


def test_demo_data_is_separate(s):
    d = sv.demo_settings(s)
    assert d.db_path != s.db_path and d.notify_channels == []


def test_watcher_new_only_and_persistent(s, llm, mails):
    af = FakeAirflow()
    af.add("bellek")
    w = sv.Watcher(s)
    assert w.baseline(af) == 1
    assert w.poll(af)["results"] == [] and mails["sent"] == []
    af.add("eksik_kolon"); af.add("duplicate_key")
    assert len(w.poll(af)["results"]) == 2
    assert len(mails["sent"]) == 1  # iki hata, tek özet mail
    w.close()
    w = sv.Watcher(s)  # program yeniden başladı
    assert w.poll(af)["results"] == [] and len(mails["sent"]) == 1
    af.add("eksik_kolon", run="run2")  # aynı hata tekrarladı: yeni mail yok
    calls = llm["calls"]
    w.poll(af)
    assert len(mails["sent"]) == 1 and llm["calls"] == calls
    w.close()


def test_watcher_retries_mail_then_gives_up(s, llm, mails):
    af, w = FakeAirflow(), sv.Watcher(s)
    af.add("bellek")
    mails["ok"] = False
    assert "gönderilemedi" in w.poll(af)["note"]
    mails["ok"] = True
    w.poll(af)
    assert len(mails["sent"]) == 1 and llm["calls"] == 1  # mail tekrarında model çağrılmadı
    af.add("eksik_kolon")
    mails["ok"] = False
    for _ in range(3):
        w.poll(af)
    mails["ok"] = True
    assert w.poll(af)["note"] == "" and len(mails["sent"]) == 1
    w.close()


def test_watcher_reports_undiagnosed_after_three_attempts(s, llm, mails):
    af, w = FakeAirflow(), sv.Watcher(s)
    af.add("bellek")
    llm["ok"] = False
    w.poll(af), w.poll(af)
    assert mails["sent"] == []
    w.poll(af)
    assert mails["sent"] == [([], [("daily_finance_load.calc_headcount", "model yok")])]
    w.poll(af)
    assert len(mails["sent"]) == 1
    w.close()
