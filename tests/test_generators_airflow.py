from pathlib import Path

from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.generators.airflow import generate_airflow_dag


BASE_DIR = Path(__file__).resolve().parents[1]


def _contract(filename: str):
    return load_contract(BASE_DIR / "examples" / "contracts" / filename)


def test_dag_id_matches_dataset_name():
    contract = _contract("customers_orders.yml")
    dag = generate_airflow_dag(contract)
    assert 'dag_id="customers_orders_ingestion"' in dag


def test_schedule_matches_contract():
    contract = _contract("customers_orders.yml")
    dag = generate_airflow_dag(contract)
    assert 'schedule="0 3 * * *"' in dag


def test_default_args_present():
    contract = _contract("customers_orders.yml")
    dag = generate_airflow_dag(contract)
    assert "default_args" in dag
    assert '"owner"' in dag
    assert contract.owner in dag
    assert '"retries"' in dag
    assert "timedelta" in dag
    assert '"email_on_failure"' in dag


def test_tags_included():
    contract = _contract("customers_orders.yml")
    dag = generate_airflow_dag(contract)
    for tag in contract.tags:
        assert tag in dag


def test_catchup_false_and_max_active_runs():
    contract = _contract("customers_orders.yml")
    dag = generate_airflow_dag(contract)
    assert "catchup=False" in dag
    assert "max_active_runs=1" in dag


def test_task_chain_present():
    contract = _contract("customers_orders.yml")
    dag = generate_airflow_dag(contract)
    assert "start >> ingest >> end" in dag


def test_s3_csv_uses_python_operator():
    contract = _contract("customers_orders.yml")  # source: s3_csv
    dag = generate_airflow_dag(contract)
    assert "PythonOperator" in dag
    assert "python_callable=_ingest" in dag
    assert contract.source.path in dag


def test_postgres_uses_postgres_operator():
    from hsl_datacore.contracts.models import Contract, Source, Column
    contract = Contract(
        dataset_name="pg_test",
        layer="staging",
        owner="data_team",
        dbt_schema="analytics",
        materialization="view",
        source=Source(type="postgres", path="db://prod/orders", schedule="0 2 * * *"),
        schema=[Column(name="id", type="string", nullable=False)],
    )
    dag = generate_airflow_dag(contract)
    assert "PostgresOperator" in dag
    assert "postgres_conn_id" in dag
    assert contract.source.path in dag


def test_kinesis_uses_python_operator():
    from hsl_datacore.contracts.models import Contract, Source, Column
    contract = Contract(
        dataset_name="kinesis_test",
        layer="raw",
        owner="data_team",
        dbt_schema="analytics",
        materialization="view",
        source=Source(type="kinesis", path="arn:aws:kinesis:us-east-1:123:stream/events", schedule="@continuous"),
        schema=[Column(name="event_id", type="string", nullable=False)],
    )
    dag = generate_airflow_dag(contract)
    assert "PythonOperator" in dag
    assert "python_callable=_ingest" in dag
    assert contract.source.path in dag
