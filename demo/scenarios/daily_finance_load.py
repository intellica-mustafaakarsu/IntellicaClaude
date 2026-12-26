"""Demo DAG kaynağı (mock Airflow'un get_dag_source aracı bunu döndürür)."""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

default_args = {"owner": "dwh", "retries": 1, "retry_delay": timedelta(minutes=5)}

with DAG(
    dag_id="daily_finance_load",
    start_date=datetime(2026, 1, 1),
    schedule="0 3 * * *",
    catchup=False,
    default_args=default_args,
    tags=["dwh", "finance"],
) as dag:

    extract_budget = SQLExecuteQueryOperator(
        task_id="extract_budget",
        conn_id="trino_dwh",
        sql="sql/ods/extract_budget.sql",
    )

    load_invoices = SQLExecuteQueryOperator(
        task_id="load_ods_invoices",
        conn_id="postgres_dwh",
        sql="sql/ods/load_ods_invoices.sql",
    )

    build_fact_expense = SQLExecuteQueryOperator(
        task_id="build_fact_expense",
        conn_id="postgres_dwh",
        sql="""
            INSERT INTO dwh.fact_expense (invoice_id, cost_center_id, invoice_date, amount, budget_amount)
            SELECT s.invoice_id, s.cost_center_id, s.invoice_date, s.amount, e.budget_amount
            FROM stg.invoices s
            LEFT JOIN ods.budget_daily e
              ON e.cost_center = s.cost_center_cd AND e.invoice_date = s.invoice_date
            WHERE s.invoice_date = '{{ ds }}';
        """,
    )

    def _calc_headcount(**ctx):
        import pandas as pd
        from airflow.providers.postgres.hooks.postgres import PostgresHook

        hook = PostgresHook("postgres_dwh")
        # Tüm personel geçmişi belleğe alınıyor
        df = hook.get_pandas_df("SELECT * FROM hr.employee_history")
        headcount = df.groupby("department_id").apply(lambda g: g.loc[g["active"], "employee_id"].nunique())
        hook.insert_rows("hr.fact_headcount", list(headcount.reset_index().itertuples(index=False)), replace=True)

    calc_headcount = PythonOperator(task_id="calc_headcount", python_callable=_calc_headcount)

    extract_budget >> load_invoices >> build_fact_expense >> calc_headcount
