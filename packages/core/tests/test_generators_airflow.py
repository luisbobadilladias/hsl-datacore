from pathlib import Path

from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.contracts.models import Contract, HSLExtensions, ODCSServer, ODCSObject, ODCSProperty
from hsl_datacore.generators.airflow import generate_airflow_dag


BASE_DIR = Path(__file__).resolve().parents[1]


def _load(filename: str):
    return load_contract(BASE_DIR / "examples" / "contracts" / filename)


def _make_contract(source_type: str, source_location: str, **kwargs) -> Contract:
    return Contract(
        apiVersion="3.1.0",
        kind="DataContract",
        id=f"urn:datacontract:test:{source_type}",
        status="active",
        name=f"{source_type}_test",
        owner="data_team",
        servers={"source": ODCSServer(type=source_type, location=source_location)},
        schema=[ODCSObject(name=f"{source_type}_test", properties=[
            ODCSProperty(name="id", type="string", required=True)
        ])],
        x_hsl=HSLExtensions(schedule="0 2 * * *", **kwargs),
    )


def test_dag_id_matches_dataset_name():
    contract = _load("customers_orders.yml")
    dag = generate_airflow_dag(contract)
    assert 'dag_id="customers_orders_ingestion"' in dag


def test_schedule_comes_from_x_hsl():
    contract = _load("customers_orders.yml")
    dag = generate_airflow_dag(contract)
    assert 'schedule="0 3 * * *"' in dag


def test_default_args_present():
    contract = _load("customers_orders.yml")
    dag = generate_airflow_dag(contract)
    assert "default_args" in dag
    assert '"owner"' in dag
    assert contract.owner in dag
    assert '"retries"' in dag
    assert "timedelta" in dag
    assert '"email_on_failure"' in dag


def test_tags_included():
    contract = _load("customers_orders.yml")
    dag = generate_airflow_dag(contract)
    for tag in contract.tags:
        assert tag in dag


def test_catchup_false_and_max_active_runs():
    contract = _load("customers_orders.yml")
    dag = generate_airflow_dag(contract)
    assert "catchup=False" in dag
    assert "max_active_runs=1" in dag


def test_task_chain_present():
    contract = _load("customers_orders.yml")
    dag = generate_airflow_dag(contract)
    assert "start >> ingest >> end" in dag


def test_s3_uses_python_operator():
    contract = _load("customers_orders.yml")  # server type: s3
    dag = generate_airflow_dag(contract)
    assert "PythonOperator" in dag
    assert "python_callable=_ingest" in dag
    assert contract.primary_server.location in dag


def test_postgres_uses_postgres_operator():
    contract = _make_contract("postgres", "db://prod/orders")
    dag = generate_airflow_dag(contract)
    assert "PostgresOperator" in dag
    assert "postgres_conn_id" in dag
    assert "db://prod/orders" in dag


def test_kinesis_uses_python_operator():
    contract = _make_contract("kinesis", "arn:aws:kinesis:us-east-1:123:stream/events")
    dag = generate_airflow_dag(contract)
    assert "PythonOperator" in dag
    assert "python_callable=_ingest" in dag
    assert "arn:aws:kinesis:us-east-1:123:stream/events" in dag
