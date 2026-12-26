"""Streamlit arayüzü.  Başlatmak için:  streamlit run app.py"""
from __future__ import annotations

import time as _time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

from triage_agent import service
from triage_agent.config import Settings
from triage_agent.mail import build_summary
from triage_agent.memory import IncidentMemory

st.set_page_config(page_title="Airflow Hata Teşhis Agent'ı", page_icon="🩺", layout="wide")

DEMO, REAL = "Demo modu", "Gerçek Airflow"
SEVERITY = {"dusuk": "🟢 Düşük", "orta": "🟡 Orta", "yuksek": "🟠 Yüksek", "kritik": "🔴 Kritik"}
CATEGORY = {"kod_hatasi": "Kod hatası", "veri_kalitesi": "Veri kalitesi", "kaynak_sistem": "Kaynak sistem", "kaynak_yetersizligi": "Kaynak yetersizliği",
            "yetki": "Yetki", "zaman_asimi": "Zaman aşımı", "upstream_bagimlilik": "Upstream bağımlılığı", "altyapi": "Altyapı", "bilinmiyor": "Bilinmiyor"}
STATE = {"bekliyor": "⏳ Sırada", "calisiyor": "🔎 Teşhis ediliyor", "bitti": "✅ Bitti", "hata": "❌ Teşhis edilemedi"}
ss = st.session_state


@st.cache_resource
def worker() -> ThreadPoolExecutor:
    """Tüm sekmeler için tek işçi: yerel model aynı anda tek teşhis yapar, izleme ve elle teşhis çakışmaz."""
    return ThreadPoolExecutor(max_workers=1, thread_name_prefix="teshis")


@st.cache_data(ttl=30, show_spinner="Bağlantılar kontrol ediliyor…")
def statuses(real: bool) -> dict[str, tuple[bool, str]]:
    s = Settings()
    out = {"Dil modeli": service.llm_status(s)}
    if real:
        out = {"Airflow": service.airflow_status(s), **out, "Outlook": service.outlook_status(s)}
    return out


@st.cache_data(ttl=300, show_spinner="DAG listesi alınıyor…")
def dag_names(real: bool) -> list[str]:
    return (service.connect_airflow(Settings()) if real else service.demo_airflow()).list_dags()


def local_time(iso: str) -> str:
    """Airflow UTC döndürür; tarih filtresiyle tutarlı olsun diye yerel saate çevir."""
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%d.%m.%Y %H:%M")
    except (TypeError, ValueError):
        return "-"


def minutes(seconds: float) -> str:
    return f"{seconds:.0f} sn" if seconds < 60 else f"{seconds / 60:.0f} dk"


# ---------- kenar çubuğu ----------
with st.sidebar:
    st.title("🩺 Hata Teşhis Agent'ı")
    mode = st.radio("Çalışma modu", [DEMO, REAL], key="mode")
    is_real = mode == REAL
    st.subheader("Bağlantılar")
    for name, (ok, msg) in statuses(is_real).items():
        st.markdown(f"{'🟢' if ok else '🔴'} **{name}**")
        st.caption(msg)
    if not is_real:
        st.caption("Demo modunda Airflow ve Outlook kullanılmaz; hatalar örnek verilerdir.")
    if st.button("Bağlantıları yenile"):
        statuses.clear()
        dag_names.clear()
        st.rerun()
    st.divider()
    st.caption("Agent Airflow'da hiçbir şeyi değiştirmez; yalnızca okur ve önerir.")

settings = Settings() if is_real else service.demo_settings(Settings())
settings.ensure_dirs()
connect = (lambda s=settings: service.connect_airflow(s)) if is_real else service.demo_airflow

if ss.get("active_mode") != mode:  # mod değişince eski modun listesi ve izlemesi ekranda kalmasın
    ss.active_mode = mode
    for k in ("refs", "truncated", "batch", "watch_on", "watch_scope", "watch_log", "watch_job", "table"):
        ss.pop(k, None)


# ---------- ortak parçalar ----------
def report_card(r) -> None:
    d = r.diagnosis
    with st.container(border=True):
        st.markdown(f"#### `{r.ref.dag_id}.{r.ref.task_id}`")
        a, b, c, e = st.columns([3, 5, 2, 3])
        a.metric("Önem", SEVERITY.get(d.get("severity"), "-"))
        b.metric("Kategori", CATEGORY.get(d.get("category"), str(d.get("category", "-"))))
        try:
            c.metric("Güven", f"%{round(float(d.get('confidence', 0)) * 100)}")
        except (TypeError, ValueError):
            c.metric("Güven", "-")
        e.metric("Yeniden dene?", "Evet" if d.get("retry_recommended") else "Hayır")
        st.markdown("**Özet**")
        st.text(d.get("summary", ""))
        st.markdown("**Kök neden**")
        st.text(d.get("root_cause", ""))
        st.markdown("**Kanıt (logdan)**")
        st.code("\n".join(map(str, d.get("evidence", []))) or "-", language=None, wrap_lines=True)
        st.markdown("**Çözüm adımları**")
        st.text("\n".join(f"{i}. {x}" for i, x in enumerate(d.get("suggested_fix", []), 1)) or "-")
        for k in ("evidence_note", "context_note"):
            if d.get(k):
                st.warning(d[k])
        with st.expander("Logun son kısmı (maskelenmiş)"):
            st.code(r.log_tail or "-", language=None)
        t = r.trace
        foot = f"Run: {r.ref.run_id}, deneme {r.ref.try_number}"
        if r.reused_from:
            foot += f" · Tekrar eden hata, #{r.reused_from} teşhisi kullanıldı (model çağrılmadı)"
        elif t.get("trace_id"):
            foot += f" · Olay #{r.incident_id} · {minutes(t['sure_s'])} · {t['arac_cagrisi']} araç · {t['input_tokens'] + t['output_tokens']} token"
        st.caption(foot)


def mail_preview(results, failures) -> None:
    subject, html, attachments = build_summary(results, settings, failures)
    st.info("Demo modu: mail gönderilmedi, aşağıda önizlemesi var.")
    st.text(f"Konu: {subject}")
    if attachments:
        st.text("Ekler: " + ", ".join(n for n, _ in attachments))
    st.iframe(html, height=600)


# ---------- tarama ----------
def scan_tab() -> None:
    if is_real:
        default = (date.today() - timedelta(days=7), date.today())
    else:  # demo verisi sabit tarihli: varsayılan aralık onu kapsasın
        days = [datetime.fromisoformat(s["task"]["end_date"]).astimezone().date() for s in service.demo_airflow().scenarios.values()]
        default = (min(days), max(days))
    c1, c2, c3 = st.columns([2, 1, 2])
    period = c1.date_input("Tarih aralığı", value=default, format="DD.MM.YYYY", key=f"period_{is_real}")
    scope = c2.radio("Kapsam", ["Tüm DAG'lar", "Tek DAG"], key="scope")
    dag_id = None
    if scope == "Tek DAG":
        try:
            dag_id = c3.selectbox("DAG", dag_names(is_real), index=None, placeholder="DAG adı yazıp arayın", key="dag")
        except Exception as e:
            c3.error(service.explain(e))
    if scope == "Tek DAG" and not dag_id:
        c3.caption("Listelemek için bir DAG seçin.")

    ready = len(period) == 2 and (scope != "Tek DAG" or dag_id)
    if st.button("Hataları listele", type="primary", disabled=not ready):
        since = datetime.combine(period[0], time.min).astimezone()
        until = datetime.combine(period[1], time.max).astimezone()
        try:
            with st.spinner("Airflow taranıyor…"):
                af = connect()
                ss.refs = af.list_failed_task_instances(since, until, dag_id)
                ss.truncated = af.truncated
            ss.pop("batch", None)
            ss.pop("table", None)
        except Exception as e:
            st.error(service.explain(e))

    auto_watch(dag_id, ready)
    refs = ss.get("refs")
    if refs is None:
        st.info("Tarih aralığını ve kapsamı seçip **Hataları listele** düğmesine basın.")
        return
    if not refs:
        st.success("Bu aralıkta hata alan task yok.")
        return
    if ss.get("truncated"):
        st.warning("Çok fazla kayıt var, liste kesildi. Daha kısa bir aralık ya da tek DAG seçin.")

    st.subheader(f"{len(refs)} hata bulundu")
    select_all = st.checkbox("Hepsini seç", key="select_all")
    event = st.dataframe(
        pd.DataFrame([{"Bitiş": local_time(r.end_date), "DAG": r.dag_id, "Task": r.task_id,
                       "Deneme": r.try_number, "Run": r.run_id} for r in refs]),
        hide_index=True, on_select="rerun", selection_mode="multi-row", key="table",
    )
    chosen = refs if select_all else [refs[i] for i in event.selection.rows if i < len(refs)]

    m1, m2 = st.columns(2)
    mail = m1.checkbox("Sonucu mail at", key="mail", help=None if is_real else "Demo modunda mail gönderilmez, önizlemesi gösterilir.")
    force = m2.checkbox("Önceki teşhisi kullanma", key="force", help=f"Kapalıyken son {settings.dedup_hours} saatte teşhis edilmiş aynı hata için model yeniden çağrılmaz.")
    running = "batch" in ss and not ss.batch.done
    est = service.estimate_seconds(settings)
    if chosen:
        st.caption(f"{len(chosen)} hata seçildi. " + (f"Tahmini süre: yaklaşık {minutes(est * len(chosen))}." if est else "Tahmini süre için henüz ölçüm yok."))
    else:
        st.caption("Teşhis edilecek satırları tablonun solundaki kutulardan seçin.")
    if st.button("Teşhis et", type="primary", disabled=not chosen or running):
        ss.batch = service.Batch([service.Item(replace(r)) for r in chosen], mail=mail and is_real)
        ss.want_preview = mail and not is_real
        worker().submit(service.run_batch, ss.batch, connect, settings, force)
        st.rerun()
    if "batch" in ss:
        if ss.batch.done:  # tek satırlık koşul ifadesi yazılırsa Streamlit sonucu (None) ekrana basar
            batch_result()
        else:
            batch_progress()


@st.fragment(run_every=2)
def batch_progress() -> None:
    b = ss.get("batch")
    if b is None or b.done:
        st.rerun()
    finished = sum(i.state in ("bitti", "hata") for i in b.items)
    st.progress(finished / len(b.items), text=f"{finished}/{len(b.items)} tamamlandı")
    for i in b.items:
        st.markdown(f"{STATE[i.state]} — `{i.ref.dag_id}.{i.ref.task_id}`")
    elapsed = (datetime.now().astimezone() - b.started).total_seconds()
    st.caption(f"Geçen süre: {minutes(elapsed)}. Yerel model yavaştır; bu sırada diğer sekmelere bakabilirsiniz.")


def batch_result() -> None:
    b = ss.batch
    for name, why in b.failures:
        st.error(f"{name}: {why}")
    if b.mail_ok is not None:
        (st.success if b.mail_ok else st.error)(b.mail_note)
    if b.results:
        st.subheader("Teşhis raporları")
        if ss.get("want_preview"):
            with st.expander("Mail önizlemesi", expanded=True):
                mail_preview(b.results, b.failures)
        for r in b.results:
            report_card(r)


# ---------- otomatik izleme ----------
def watch_poll(scope_dag, first: bool) -> dict:
    """İşçi thread'inde çalışır."""
    w = service.Watcher(settings)
    try:
        af = connect()
        if first:
            return {"baseline": w.baseline(af, scope_dag), "at": datetime.now()}
        return w.poll(af, scope_dag)
    finally:
        w.close()


def auto_watch(dag_id, ready) -> None:
    with st.expander("Otomatik izleme", expanded=bool(ss.get("watch_on"))):
        if not is_real:
            st.caption("Yalnızca Gerçek Airflow modunda kullanılabilir.")
            return
        c1, c2 = st.columns([2, 1])
        every = c2.number_input("Kontrol aralığı (dakika)", 1, 120, 5, key="watch_every")
        on = c1.toggle("Yeni hataları teşhis et ve mail at", key="watch_on", disabled=not ready,
                       help="Seçili kapsamdaki yeni hatalar. Yalnızca bu sayfa açıkken çalışır.")
        if not on:
            for k in ("watch_job", "watch_next", "watch_scope", "watch_first", "watch_log"):
                ss.pop(k, None)
            st.caption("Kapalı. Açtığınız anda var olan hatalar atlanır, yalnızca sonrakiler işlenir.")
            return
        watch_loop(dag_id, int(every) * 60)


@st.fragment(run_every=5)
def watch_loop(dag_id, every_s: int) -> None:
    log = ss.setdefault("watch_log", [])
    if ss.get("watch_scope", "-") != (dag_id or "*"):  # ilk açılış ya da kapsam değişti
        ss.watch_scope = dag_id or "*"
        ss.watch_first, ss.watch_next = True, 0
    job = ss.get("watch_job")
    if job is not None and job.done():
        ss.watch_job, ss.watch_next = None, _time.time() + every_s
        try:
            out = job.result()
            if "baseline" in out:
                ss.watch_first = False
                log.append(f"{out['at']:%H:%M} İzleme başladı; var olan {out['baseline']} yeni kayıt atlandı.")
            elif out["results"] or out["failures"]:
                names = ", ".join(f"{r.ref.dag_id}.{r.ref.task_id}" for r in out["results"])
                log.append(f"{out['at']:%H:%M} {len(out['results'])} yeni teşhis {names}. {out['note']}")
            else:
                log.append(f"{out['at']:%H:%M} Yeni hata yok.")
        except Exception as e:
            log.append(f"{datetime.now():%H:%M} Kontrol başarısız: {service.explain(e)}")
    elif job is None and _time.time() >= ss.get("watch_next", 0):
        # Başlangıç kaydı alınana kadar tekrar denenir; yoksa eski hatalar yeni sanılırdı.
        ss.watch_job = worker().submit(watch_poll, dag_id, ss.watch_first)
    st.caption("🟢 İzleniyor: " + (dag_id or "tüm DAG'lar") + ". Sayfa kapanınca izleme durur.")
    for line in reversed(log[-8:]):
        st.text(line)


# ---------- geçmiş ----------
def history_tab() -> None:
    mem = IncidentMemory(settings.db_path)
    try:
        rows = [dict(r) for r in mem.db.execute("SELECT * FROM incidents ORDER BY id DESC LIMIT 200")]
        if not rows:
            st.info("Henüz teşhis yok.")
            return
        st.dataframe(pd.DataFrame([{"No": r["id"], "Tarih": local_time(r["created_at"]), "DAG": r["dag_id"], "Task": r["task_id"],
                                    "Kategori": r["category"], "Önem": SEVERITY.get(r["severity"], r["severity"]), "Özet": r["summary"],
                                    "Çözüm notu": r["resolution_note"] or ""} for r in rows]), hide_index=True)
        with st.form("resolve", clear_on_submit=True):
            st.markdown("**Çözüm notu ekle** (benzer hatalarda agent bu notu görür)")
            pick = st.selectbox("Olay", rows, format_func=lambda r: f"#{r['id']} {r['dag_id']}.{r['task_id']}: {(r['summary'] or '')[:80]}")
            note = st.text_input("Gerçek sebep ve yapılan düzeltme")
            if st.form_submit_button("Kaydet") and note.strip():
                mem.add_resolution(pick["id"], note.strip())
                st.rerun()
    finally:
        mem.db.close()


# ---------- trace ----------
def trace_tab() -> None:
    files = sorted((settings.data_dir / "traces").glob("*.jsonl"), reverse=True)[:100]
    if not files:
        st.info("Henüz trace yok.")
        return
    f = st.selectbox("Çalışma", files, format_func=lambda p: p.stem)
    events = service.read_trace(f)
    start = next((e for e in events if e["kind"] == "start"), {})
    end = next((e for e in events if e["kind"] == "end"), None)
    st.text(f"Task: {start.get('task', '-')}\nHata: {start.get('signature', '-')}")
    if end:
        for col, (label, val) in zip(st.columns(4), [("Süre", minutes(end["sure_s"])), ("Girdi token", end["input_tokens"]),
                                                     ("Çıktı token", end["output_tokens"]), ("Araç çağrısı", end["arac_cagrisi"])]):
            col.metric(label, val)
    else:
        st.warning("Bu çalışma tamamlanmamış.")
    for e in events:
        if e["kind"] == "llm":
            st.markdown(f"🧠 **Adım {e['step']}: model** · {minutes(e['latency_s'])} · {e['input_tokens']}+{e['output_tokens']} token → `{', '.join(e['tool_calls']) or 'metin'}`")
            if e.get("text"):
                st.code(e["text"], language=None, wrap_lines=True)
        elif e["kind"] == "tool":
            with st.expander(f"🔧 {e['name']} · {e['output_chars']} karakter"):
                st.json(e["args"])
                st.code(e["output_preview"], language=None)
        elif e["kind"] == "context_truncated":
            st.warning("Modelin bağlamı doldu, girdi kesildi.")


# ---------- değerlendirme ----------
def eval_tab() -> None:
    rep = service.latest_eval()
    if rep is None:
        st.info("Tamamlanmış ölçüm yok. Terminalde: `python -m triage_agent eval`")
        return
    s = rep["ozet"]
    st.caption(f"Model: {rep['model']} · {rep['tarih']}")
    for col, (label, val) in zip(st.columns(5), [("Doğru satır", s["satir"]), ("Kategori", s["kategori"]), ("Retry kararı", s["retry"]),
                                                 ("Kök neden", s["kok_neden"]), ("Ortalama süre", minutes(s["ortalama_sure_s"]))]):
        col.metric(label, val)
    (st.success if s["hedef_tuttu"] else st.warning)(
        f"Hedef: 10 vakanın en az 8'inde doğru log satırı. {'Tuttu' if s['hedef_tuttu'] else 'Tutmadı'}.")
    mark = {True: "✅", False: "❌", None: "–"}
    st.dataframe(pd.DataFrame([{"Vaka": r["vaka"], "Doğru satır": mark[r["satir"]], "Kategori": mark[r["kategori"]], "Retry": mark[r["retry"]],
                                "Kök neden": mark[r["kok_neden"]], "Puan": r["puan"], "Süre (sn)": round(r["sure_s"]),
                                "Token": r["input_tokens"] + r["output_tokens"]} for r in rep["vakalar"]]), hide_index=True)
    st.caption("Vakalar sentetiktir ve her biri bir kez çalıştırılır; sonuç gerçek hatalardaki başarının kanıtı değil, göstergesidir.")


tabs = st.tabs(["Tarama", "Geçmiş", "Trace", "Değerlendirme"])
for tab, render in zip(tabs, (scan_tab, history_tab, trace_tab, eval_tab)):
    with tab:
        render()
