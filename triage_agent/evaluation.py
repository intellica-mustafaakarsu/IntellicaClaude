"""Değerlendirme (eval): sentetik vakalarda agent'ı çalıştırır, LLM kullanmadan puanlar.

Vakalar: demo/scenarios + eval/cases. Beklenen cevaplar: eval/expected.json (ölçümden önce yazıldı).
Her vaka boş ve geçici bir hafızayla çalışır; önceki teşhisler puanı etkilemez.
"""
from __future__ import annotations

import json
import re
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .agent import triage
from .airflow_client import MockAirflowClient
from .config import Settings
from .memory import IncidentMemory
from .providers import Provider
from .redact import redact

ROOT = Path(__file__).resolve().parent.parent
CASE_DIRS = [ROOT / "demo" / "scenarios", ROOT / "eval" / "cases"]
EXPECTED = ROOT / "eval" / "expected.json"
RESULTS_DIR = ROOT / "eval" / "results"
MAX_EVIDENCE_LINES = 10  # logun yarısını kanıt diye göndermek "yeri göstermek" sayılmaz
TARGET_RATIO = 0.8  # INTENT.md: 10 vakanın en az 8'inde doğru satır


def load_cases() -> list[tuple[str, MockAirflowClient, dict[str, Any]]]:
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    return [(sc["name"], mock, expected[sc["name"]])
            for mock in map(MockAirflowClient, CASE_DIRS) for sc in mock.scenarios.values()]


def _lower(text: str) -> str:
    return text.replace("İ", "i").lower()


def score(diag: dict[str, Any], expected: dict[str, Any], log: str) -> dict[str, Any]:
    evidence = [e.strip() for e in diag.get("evidence", []) if isinstance(e, str) and e.strip()]
    verified = [e for e in evidence if e in log]
    text = _lower(f"{diag.get('summary', '')} {diag.get('root_cause', '')}")
    checks: dict[str, bool | None] = {
        "satir": len(evidence) <= MAX_EVIDENCE_LINES and any(s in e for s in expected["satir"] for e in verified),
        "kategori": diag.get("category") in expected["kategori"],
        "retry": None if expected["retry"] is None else diag.get("retry_recommended") is expected["retry"],
        "kok_neden": all(any(_lower(w) in text for w in group) for group in expected["anahtar"]),
    }
    applicable = [v for v in checks.values() if v is not None]
    return {**checks, "puan": round(100 * sum(applicable) / len(applicable)),
            "kanit_dogrulama": round(len(verified) / len(evidence), 2) if evidence else 0.0}


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def ratio(key: str) -> str:
        vals = [r[key] for r in rows if r[key] is not None]
        return f"{sum(vals)}/{len(vals)}"

    n = len(rows)
    return {
        "vaka": n, "satir": ratio("satir"), "kategori": ratio("kategori"), "retry": ratio("retry"),
        "kok_neden": ratio("kok_neden"), "ortalama_puan": round(sum(r["puan"] for r in rows) / n),
        "toplam_sure_s": round(sum(r["sure_s"] for r in rows), 1),
        "ortalama_sure_s": round(sum(r["sure_s"] for r in rows) / n, 1),
        "toplam_token": sum(r["input_tokens"] + r["output_tokens"] for r in rows),
        "hedef_tuttu": sum(bool(r["satir"]) for r in rows) >= TARGET_RATIO * n,
    }


def to_table(report: dict[str, Any]) -> str:
    mark = {True: "✅", False: "❌", None: "–"}
    out = [f"# Eval: {report['model']} ({report['tarih']})", "",
           "| Vaka | Doğru satır | Kategori | Retry | Kök neden | Puan | Süre (sn) | Token |",
           "|---|---|---|---|---|---|---|---|"]
    for r in report["vakalar"]:
        out.append(f"| {r['vaka']} | {mark[r['satir']]} | {mark[r['kategori']]} | {mark[r['retry']]} | "
                   f"{mark[r['kok_neden']]} | {r['puan']} | {r['sure_s']:.0f} | {r['input_tokens'] + r['output_tokens']} |")
    s = report["ozet"]
    out += [f"| **Toplam** | **{s['satir']}** | **{s['kategori']}** | **{s['retry']}** | **{s['kok_neden']}** | "
            f"**{s['ortalama_puan']}** | **{s['toplam_sure_s']:.0f}** | **{s['toplam_token']}** |", ""]
    if report["tam_set"]:
        out.append(f"Hedef (10 vakanın en az 8'inde doğru satır): {'tuttu' if s['hedef_tuttu'] else 'tutmadı'}.")
    else:
        out.append("Kısmi çalıştırma: hedef yalnızca tüm vakalar çalışınca değerlendirilir.")
    out.append("Vakalar sentetiktir ve her biri bir kez çalıştırılır; sonuç gerçek hatalardaki başarının kanıtı değil, göstergesidir.")
    return "\n".join(out) + "\n"


def run_eval(settings: Settings, make: Callable[[], Provider], only: list[str] | None = None,
             results_dir: Path = RESULTS_DIR, log: Callable[[str], None] = print) -> dict[str, Any]:
    all_cases = load_cases()
    names = [c[0] for c in all_cases]
    unknown = set(only or []) - set(names)
    if unknown:
        raise ValueError(f"Bilinmeyen vaka: {', '.join(sorted(unknown))}. Mevcut: {', '.join(names)}")
    cases = [c for c in all_cases if not only or c[0] in only]
    now = datetime.now()
    report: dict[str, Any] = {"model": settings.llm_model, "saglayici": settings.llm_provider,
                              "tarih": now.strftime("%Y-%m-%d %H:%M"), "tam_set": len(cases) == len(all_cases),
                              "adim_siniri": settings.max_steps, "vakalar": []}
    slug = re.sub(r"[^A-Za-z0-9.]+", "-", settings.llm_model)
    results_dir.mkdir(parents=True, exist_ok=True)
    base = results_dir / f"{now:%Y%m%d-%H%M%S}_{slug}"
    original_dir = settings.data_dir
    try:
        for i, (name, mock, expected) in enumerate(cases, 1):
            log(f"[{i}/{len(cases)}] {name} ...")
            with tempfile.TemporaryDirectory() as tmp:
                settings.data_dir = Path(tmp)
                settings.ensure_dirs()
                mem = IncidentMemory(settings.db_path)
                ref, t0 = mock.ref_for(name), time.time()
                try:
                    r = triage(ref, mock, mem, make(), settings, force=True)
                    diag, tr, error = r.diagnosis, r.trace, None
                except Exception as e:  # tek vaka hatası tüm ölçümü durdurmasın; vaka 0 puan alır
                    diag, tr, error = {}, {}, f"{type(e).__name__}: {e}"
                finally:
                    mem.db.close()

            row = {"vaka": name, **score(diag, expected, redact(mock.get_task_log(ref))),
                   "sure_s": round(time.time() - t0, 1), "input_tokens": tr.get("input_tokens", 0),
                   "output_tokens": tr.get("output_tokens", 0), "arac_cagrisi": tr.get("arac_cagrisi", 0),
                   "teshis": diag, "hata": redact(error) if error else None}
            report["vakalar"].append(row)
            report["ozet"] = summarize(report["vakalar"])
            # Her vakadan sonra yaz: uzun ölçüm yarıda kesilirse sonuçlar kaybolmasın.
            base.with_name(base.name + ".json").write_text(
                json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            base.with_name(base.name + ".md").write_text(to_table(report), encoding="utf-8")
            log(f"    puan {row['puan']}, {row['sure_s']:.0f} sn" + (f", HATA: {row['hata']}" if error else ""))
    finally:
        settings.data_dir = original_dir
    report["dosya"] = base.name
    return report
