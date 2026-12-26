"""Canlı demo için kasıtlı hata üreten DAG. Airflow'un dags/ klasörüne kopyalayın.

Her task farklı türde bir hata üretir; agent'ın hepsini doğru sınıflandırması beklenir.
Harici bağlantı gerektirmez.
"""
from __future__ import annotations

import random
from datetime import datetime

from airflow import DAG
from airflow.operators.python import PythonOperator


def eksik_kolon():
    import sqlite3

    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE invoices (invoice_id INT, cost_center_code TEXT, invoice_date TEXT)")
    print("Executing: SELECT invoice_id, cost_center_cd FROM invoices")
    con.execute("SELECT invoice_id, cost_center_cd FROM invoices")


def tekrar_eden_anahtar():
    import sqlite3

    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE invoices (invoice_id INT PRIMARY KEY, status_code TEXT)")
    con.execute("INSERT INTO invoices VALUES (48213, 'NEW')")
    print("Gün içinde güncellenen faturalar ekleniyor...")
    con.execute("INSERT INTO invoices VALUES (48213, 'PAID')")


def aralikli_baglanti():
    if random.random() < 0.7:
        raise ConnectionRefusedError("[Errno 111] Connection refused: trino-coordinator:8080")
    print("Bağlantı başarılı")


def bozuk_veri():
    satirlar = [{"cost_center": "CC-100", "amount": "1250.4"}, {"cost_center": "CC-200", "amount": "N/A"}]
    toplam = sum(float(r["amount"]) for r in satirlar)
    print(toplam)


try:  # agent kuruluysa callback'i bağla
    from triage_callback import triage_on_failure
    _cb = {"on_failure_callback": triage_on_failure}
except ImportError:
    _cb = {}

with DAG(
    dag_id="triage_demo",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    default_args={"retries": 0, **_cb},
    tags=["demo", "agent"],
) as dag:
    for fn in (eksik_kolon, tekrar_eden_anahtar, aralikli_baglanti, bozuk_veri):
        PythonOperator(task_id=fn.__name__, python_callable=fn)
