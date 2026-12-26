from pathlib import Path

import pytest

from triage_agent.agent import triage
from triage_agent.airflow_client import MockAirflowClient
from triage_agent.config import Settings
from triage_agent.memory import IncidentMemory, extract_error_signature, fingerprint
from triage_agent.notify import to_markdown
from triage_agent.providers.scripted import ScriptedProvider
from triage_agent.redact import redact

DEMO = Path(__file__).resolve().parent.parent / "demo" / "scenarios"

DIAG = {
    "category": "kod_hatasi", "severity": "yuksek",
    "summary": "stg.invoices tablosunda kolon adı değişmiş.",
    "root_cause": "cost_center_cd kolonu cost_center_code olarak yeniden adlandırılmış.",
    "evidence": ["psycopg2.errors.UndefinedColumn: column s.cost_center_cd does not exist"],
    "suggested_fix": ["SQL'de kolon adını güncelle"], "retry_recommended": False, "confidence": 0.9,
}


@pytest.fixture
def env(tmp_path):
    s = Settings()
    s.data_dir = tmp_path
    s.ensure_dirs()
    return s, MockAirflowClient(DEMO), IncidentMemory(s.db_path)


def test_redact():
    t = "postgresql://etl_user:Ornek!Sifre1@192.0.2.15:5432/dwh password=abc123 Bearer eyJhbGci.x.y mail ornek@example.com"
    r = redact(t)
    assert "Ornek!Sifre1" not in r and "abc123" not in r and "eyJhbGci" not in r and "ornek@" not in r
    assert "etl_user:***@192.0.2.15" in r


def test_signature_and_fingerprint():
    log = (DEMO / "01_eksik_kolon.log").read_text()
    sig = extract_error_signature(log)
    assert sig.startswith("psycopg2.errors.UndefinedColumn")
    assert fingerprint("Key (id)=(48213) already exists") == fingerprint("Key (id)=(99) already exists")


def test_all_scenarios_signature():
    m = MockAirflowClient(DEMO)
    for sc in m.scenarios.values():
        ref = m.ref_for(sc["name"])
        sig = extract_error_signature(m.get_task_log(ref))
        assert sig, sc["name"]
        print(sc["name"], "->", sig[:100])


def test_agent_loop_tools_and_memory(env):
    s, mock, mem = env
    ref = mock.ref_for("eksik_kolon")
    prov = ScriptedProvider([
        [("get_task_history", {"limit": 5}), ("search_log", {"pattern": "HINT"})],
        [("search_past_incidents", {"query": "UndefinedColumn cost_center_cd"})],
        [("submit_diagnosis", DIAG)],
    ])
    r = triage(ref, mock, mem, prov, s)
    assert r.diagnosis["category"] == "kod_hatasi"
    assert r.incident_id == 1
    assert "evidence_note" not in r.diagnosis  # kanıt logda birebir var
    outs = dict(prov.seen_tool_results)
    assert any("cost_center_code" in v for v in outs.values())
    assert "Teşhis et." in prov.user and "UndefinedColumn" in prov.user
    assert r.trace["arac_cagrisi"] == 3
    md = to_markdown(r)
    assert "Kök neden" in md and "#1" in md

    # Aynı hata tekrar: LLM çağrılmadan önceki teşhis kullanılmalı
    prov2 = ScriptedProvider([])
    r2 = triage(ref, mock, mem, prov2, s)
    assert r2.reused_from == 1 and r2.diagnosis["summary"].startswith("[TEKRAR]")

    # Hafızada arama + insan notu
    mem.add_resolution(1, "Kaynak sistem kolonu yeniden adlandırdı; mapping güncellendi.")
    hits = mem.search("psycopg2.errors.UndefinedColumn: column s.cost_center_cd does not exist")
    assert hits and hits[0]["ayni_imza"] and "mapping" in hits[0]["cozum_notu"]


def test_redaction_reaches_llm(env):
    s, mock, mem = env
    prov = ScriptedProvider([[("search_log", {"pattern": "Connection string"})], [("submit_diagnosis", {**DIAG, "evidence": ["uydurma satır"]})]])
    r = triage(mock.ref_for("duplicate_key"), mock, mem, prov, s)
    everything = prov.user + "".join(v for _, v in prov.seen_tool_results)
    assert "Ornek!Sifre1" not in everything
    assert "evidence_note" in r.diagnosis  # uydurma kanıt yakalandı


def test_max_steps_forces_submit(env):
    s, mock, mem = env
    s.max_steps = 2
    prov = ScriptedProvider([[("get_dag_source", {})], [("submit_diagnosis", DIAG)]])
    r = triage(mock.ref_for("bellek"), mock, mem, prov, s)
    assert r.diagnosis["summary"] == DIAG["summary"]


def test_tool_errors_do_not_crash(env):
    s, mock, mem = env
    prov = ScriptedProvider([[("search_log", {"pattern": "("}), ("yok_boyle_arac", {})], [("submit_diagnosis", DIAG)]])
    triage(mock.ref_for("trino_baglanti"), mock, mem, prov, s)
    outs = [v for _, v in prov.seen_tool_results]
    assert outs[0].startswith("Geçersiz regex") and outs[1].startswith("Bilinmeyen araç")


def test_teams_card(env, monkeypatch):
    s, mock, mem = env
    sent = {}
    import triage_agent.notify as n

    class R:
        def raise_for_status(self): pass
    monkeypatch.setattr(n.requests, "post", lambda url, json, timeout: sent.update(json) or R())
    s.notify_channels, s.teams_webhook_url = ["teams", "file"], "https://example/webhook"
    r = triage(mock.ref_for("eksik_kolon"), mock, mem, ScriptedProvider([[("submit_diagnosis", DIAG)]]), s)
    done = n.send(r, s)
    assert "teams" in done and any(d.startswith("file:") for d in done)
    body = sent["attachments"][0]["content"]["body"]
    assert body[2]["type"] == "FactSet"


def test_text_json_fallback(env):
    """Yerel modeller teşhisi araç yerine düz metin JSON olarak yazabilir."""
    import json as _j
    from triage_agent.providers import StepResult

    s, mock, mem = env

    class TextOnly(ScriptedProvider):
        def step(self, tools, force_tool=None):
            return StepResult(text="İşte teşhis:\n```json\n" + _j.dumps(DIAG, ensure_ascii=False) + "\n```")

    r = triage(mock.ref_for("eksik_kolon"), mock, mem, TextOnly([]), s)
    assert r.diagnosis["category"] == "kod_hatasi" and r.incident_id


def test_model_never_calls_tools(env):
    from triage_agent.providers import StepResult

    s, mock, mem = env
    s.max_steps = 3

    class Silent(ScriptedProvider):
        def step(self, tools, force_tool=None):
            return StepResult(text="Bilmiyorum.")

    r = triage(mock.ref_for("bellek"), mock, mem, Silent([]), s)
    assert r.diagnosis["category"] == "bilinmiyor"


def test_task_info_and_tool_errors_are_redacted(env):
    """Log dışındaki metinler de (task bilgisi, araç hatası) maskelenmeden modele gitmemeli."""
    s, mock, mem = env
    ref = mock.ref_for("eksik_kolon")

    class Leaky:
        def __getattr__(self, name):
            return getattr(mock, name)

        def get_task_instance(self, r):
            return {**mock.get_task_instance(r), "hostname": "postgresql://etl:Ornek!Sifre1@db"}

        def get_dag_source(self, dag_id):
            raise RuntimeError("bağlanamadı: postgresql://etl:Ornek!Sifre1@db/dwh")

    prov = ScriptedProvider([[("get_dag_source", {})], [("submit_diagnosis", DIAG)]])
    triage(ref, Leaky(), mem, prov, s)
    out = prov.seen_tool_results[0][1]
    assert out.startswith("Araç hatası") and "etl:***@db" in out
    assert "etl:***@db" in prov.user and "Ornek!Sifre1" not in prov.user + out


def test_incomplete_final_diagnosis_gets_defaults(env):
    s, mock, mem = env
    s.max_steps = 1
    r = triage(mock.ref_for("bellek"), mock, mem, ScriptedProvider([[("submit_diagnosis", {"category": "yetki", "root_cause": ""})]]), s)
    assert r.diagnosis["category"] == "yetki" and r.diagnosis["confidence"] == 0.0
    assert "manuel" in r.diagnosis["root_cause"] and r.diagnosis["evidence"]


def test_evidence_is_grounded_to_real_log_lines(env):
    """Küçük farkla yazılan kanıt gerçek satıra çevrilir, uydurma satır işaretlenir."""
    s, mock, mem = env
    ev = ["Log: psycopg2.errors.UndefinedColumn: column s.cost_center_cd does not exist",
          "HINT: Perhaps you meant to reference the column 's.cost_center_code'.",
          "psycopg2.errors.DeadlockDetected: process 12 waits for ShareLock"]
    r = triage(mock.ref_for("eksik_kolon"), mock, mem, ScriptedProvider([[("submit_diagnosis", {**DIAG, "evidence": ev})]]), s)
    log = redact(mock.get_task_log(r.ref))
    got = r.diagnosis["evidence"]
    assert got[0] == "psycopg2.errors.UndefinedColumn: column s.cost_center_cd does not exist"
    assert got[1].startswith("HINT:  Perhaps") and all(g in log for g in got[:2])
    assert got[2] == ev[2] and r.diagnosis["evidence_note"].startswith("1 ")


def test_model_sees_history_and_category_meanings(env):
    from triage_agent.tools import SUBMIT_SCHEMA
    s, mock, mem = env
    prov = ScriptedProvider([[("submit_diagnosis", DIAG)]])
    triage(mock.ref_for("trino_baglanti"), mock, mem, prov, s)
    assert "Son çalışmalar (en yeni önce): failed (6 sn), success" in prov.user
    assert "metadata veritabanı" in SUBMIT_SCHEMA["properties"]["category"]["description"]


def test_turkish_letters_in_enum_values_are_normalized(env):
    s, mock, mem = env
    d = {**DIAG, "severity": "Yüksek", "category": "Kod hatası"}
    r = triage(mock.ref_for("eksik_kolon"), mock, mem, ScriptedProvider([[("submit_diagnosis", d)]]), s)
    assert (r.diagnosis["severity"], r.diagnosis["category"]) == ("yuksek", "kod_hatasi")
