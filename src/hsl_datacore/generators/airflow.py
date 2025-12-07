# src/hsl_datacore/generators/airflow.py
from hsl_datacore.contracts.models import Contract

def generate_airflow_dag(contract: Contract) -> str:
    return f"""from airflow import DAG
from airflow.operators.empty import EmptyOperator
from datetime import datetime

with DAG(
    dag_id="{contract.dataset_name}_ingestion",
    schedule="{contract.source.schedule}",
    start_date=datetime(2024, 1, 1),
    catchup=False,
    tags={contract.tags},
) as dag:
    start = EmptyOperator(task_id="start")
    end = EmptyOperator(task_id="end")

    start >> end
"""