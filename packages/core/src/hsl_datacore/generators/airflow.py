# src/hsl_datacore/generators/airflow.py
from pathlib import PurePosixPath

from hsl_datacore.artifacts import AIRFLOW_DAG, Artifact
from hsl_datacore.contracts.models import Contract
from hsl_datacore.registry import GenerateContext


class AirflowGenerator:
    """Generator plugin: one Airflow DAG per contract."""

    name = "airflow"

    def generate(self, contract: Contract, ctx: GenerateContext) -> list[Artifact]:
        path = PurePosixPath("airflow", "dags", f"{contract.dataset_name}_dag.py")
        return [Artifact(path, generate_airflow_dag(contract), AIRFLOW_DAG)]


def _ingest_operator_block(contract: Contract):
    """Return (extra_import, ingest_fn, ingest_task) strings for the source type."""
    server = contract.primary_server
    source_type = server.type if server else "unknown"
    source_path = server.location if server else ""

    if source_type == "s3":
        return (
            "from airflow.operators.python import PythonOperator\n",
            f"""\
def _ingest(**context):
    # TODO: implement S3 ingestion
    # source: {source_path}
    raise NotImplementedError("S3 ingestion not yet implemented")


""",
            """\
    ingest = PythonOperator(
        task_id="ingest",
        python_callable=_ingest,
    )
""",
        )

    if source_type == "postgres":
        return (
            "from airflow.providers.postgres.operators.postgres import PostgresOperator\n",
            "",
            f"""\
    ingest = PostgresOperator(
        task_id="ingest",
        postgres_conn_id="postgres_default",  # TODO: update connection ID
        sql="-- TODO: implement extraction from {source_path}",
    )
""",
        )

    if source_type == "kinesis":
        return (
            "from airflow.operators.python import PythonOperator\n",
            f"""\
def _ingest(**context):
    # TODO: implement Kinesis ingestion
    # source: {source_path}
    raise NotImplementedError("Kinesis ingestion not yet implemented")


""",
            """\
    ingest = PythonOperator(
        task_id="ingest",
        python_callable=_ingest,
    )
""",
        )

    # fallback — unknown source type
    return (
        "from airflow.operators.empty import EmptyOperator\n",
        "",
        '    ingest = EmptyOperator(task_id="ingest")  # TODO: implement ingestion\n',
    )


def generate_airflow_dag(contract: Contract) -> str:
    extra_import, ingest_fn, ingest_task = _ingest_operator_block(contract)
    tags_repr = repr(contract.tags)

    return f"""\
from airflow import DAG
from airflow.operators.empty import EmptyOperator
{extra_import}from datetime import datetime, timedelta

default_args = {{
    "owner": "{contract.owner}",
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
    "email_on_failure": False,
    "email_on_retry": False,
}}

{ingest_fn}with DAG(
    dag_id="{contract.dataset_name}_ingestion",
    schedule="{contract.settings.schedule}",
    start_date=datetime(2024, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    tags={tags_repr},
) as dag:
    start = EmptyOperator(task_id="start")

{ingest_task}
    end = EmptyOperator(task_id="end")

    start >> ingest >> end
"""
