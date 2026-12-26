"""Eval için sentetik DAG kaynağı."""
from datetime import datetime

from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

with DAG(dag_id="hr_daily_load", start_date=datetime(2026, 1, 1), schedule="0 3 * * *", catchup=False) as dag:
    # 2026-12-12: kaynak hr.payroll yerine hr.payroll_v2 oldu
    load_payroll = SQLExecuteQueryOperator(
        task_id="load_payroll", conn_id="postgres_dwh", sql="sql/hr/load_payroll.sql",
    )
    update_dim_employee = SQLExecuteQueryOperator(
        task_id="update_dim_employee", conn_id="postgres_dwh", sql="sql/hr/update_dim_employee.sql",
    )
    export_headcount_report = BashOperator(
        task_id="export_headcount_report", bash_command="/opt/scripts/export_report.sh headcount",
    )
    load_payroll >> update_dim_employee >> export_headcount_report
