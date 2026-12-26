"""Eval için sentetik DAG kaynağı."""
from datetime import datetime

from airflow import DAG
from airflow.models import Variable
from airflow.operators.python import PythonOperator
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator
from airflow.sensors.filesystem import FileSensor


def _archive():
    print("Durum bilgisi Airflow Variable tablosuna yazılıyor")
    Variable.set("last_archived_date", "2026-12-12")


with DAG(dag_id="finance_file_import", start_date=datetime(2026, 1, 1), schedule="0 3 * * *", catchup=False) as dag:
    # Dosyayı banka entegrasyonu her sabah 05:00'ten önce bırakır
    wait_for_bank_file = FileSensor(
        task_id="wait_for_bank_file", filepath="/data/inbox/bank_statement_{{ ds_nodash }}.csv",
        poke_interval=300, timeout=3600,
    )
    load_bank_statement = SQLExecuteQueryOperator(
        task_id="load_bank_statement", conn_id="postgres_dwh", sql="sql/finance/load_bank_statement.sql",
    )
    archive_files = PythonOperator(task_id="archive_files", python_callable=_archive)
    wait_for_bank_file >> load_bank_statement >> archive_files
