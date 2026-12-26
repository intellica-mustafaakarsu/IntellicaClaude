import json

import pytest

from triage_agent import evaluation as ev
from triage_agent.config import Settings
from triage_agent.memory import extract_error_signature
from triage_agent.providers.scripted import ScriptedProvider
from triage_agent.redact import redact
from triage_agent.tools import CATEGORIES


def test_cases_and_expected_are_consistent():
    cases = ev.load_cases()
    expected = json.loads(ev.EXPECTED.read_text(encoding="utf-8"))
    assert len(cases) == 10
    assert {c[0] for c in cases} == {k for k in expected if not k.startswith("_")}
    for name, mock, exp in cases:
        log = redact(mock.get_task_log(mock.ref_for(name)))
        assert all(s in log for s in exp["satir"]), name  # beklenen satır gerçekten logda
        assert set(exp["kategori"]) <= set(CATEGORIES), name
        assert extract_error_signature(log), name
        assert "bulunamadı" not in mock.get_dag_source(mock.ref_for(name).dag_id), name


def _diag(**kw):
    return {"category": "yetki", "summary": "payroll_v2 için yetki yok", "root_cause": "GRANT eksik", "retry_recommended": False,
            "evidence": ["psycopg2.errors.InsufficientPrivilege: permission denied for table payroll_v2"], **kw}


def test_score():
    name, mock, exp = next(c for c in ev.load_cases() if c[0] == "yetki")
    log = mock.get_task_log(mock.ref_for(name))
    assert ev.score(_diag(), exp, log)["puan"] == 100
    fake = ev.score(_diag(evidence=["UYDURMA permission denied for table payroll_v2"]), exp, log)
    assert fake["satir"] is False and fake["kanit_dogrulama"] == 0
    flood = ev.score(_diag(evidence=[l for l in log.splitlines() if l.strip()]), exp, log)
    assert flood["satir"] is False  # tüm logu kanıt göstermek sayılmaz
    assert ev.score({}, exp, log)["puan"] == 0
    assert ev.score(_diag(), {**exp, "retry": None}, log)["retry"] is None


def test_run_eval_writes_results_and_survives_errors(tmp_path):
    s = Settings()
    s.data_dir = tmp_path / "veri"
    calls = iter([ScriptedProvider([[("submit_diagnosis", {**_diag(), "severity": "orta", "suggested_fix": ["GRANT iste"],
                                                          "confidence": 0.9})]])])

    def make():
        try:
            return next(calls)
        except StopIteration:
            raise ConnectionError("Ollama kapalı")

    rep = ev.run_eval(s, make, only=["yetki", "belirsiz"], results_dir=tmp_path / "r", log=lambda m: None)
    assert [r["puan"] for r in rep["vakalar"]] == [100, 0]
    assert "Ollama kapalı" in rep["vakalar"][1]["hata"]
    assert rep["tam_set"] is False and s.data_dir == tmp_path / "veri"
    assert len(list((tmp_path / "r").glob("*.json"))) == 1
    assert "Kısmi çalıştırma" in next((tmp_path / "r").glob("*.md")).read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        ev.run_eval(s, make, only=["yok"], results_dir=tmp_path / "r")
