# HSL DataCore — Implementation Runbook

**Version:** v0.1.1
**Last updated:** 2026-03-09

This document tracks everything that still needs to be built in this repo before handing off to `hsl-datacore-api`.

---

## Status Key

- `[ ]` Not started
- `[~]` In progress
- `[x]` Done

---

## 1. Airflow DAG Generator

**File:** `src/hsl_datacore/generators/airflow.py`

Current state: generates a skeleton DAG with empty `EmptyOperator` start/end tasks. No real ingestion logic.

### Tasks

- [ ] Add `default_args` block (owner, retries, retry_delay, email_on_failure)
- [ ] Add source-specific stub operators based on `source.type`:
  - [ ] `s3_csv` → `S3FileTransformOperator` or `PythonOperator` stub
  - [ ] `postgres` → `PostgresOperator` stub
  - [ ] `kinesis` → `PythonOperator` stub with Kinesis comment
- [ ] Wire up start → ingest → end task dependencies
- [ ] Use `contract.owner` in `default_args`
- [ ] Use `contract.tags` as DAG tags (already partially done)
- [ ] Add `catchup=False` and `max_active_runs=1` defaults

---

## 2. CLI Enhancements

**File:** `src/hsl_datacore/cli/main.py`

### Tasks

- [ ] Add `--validate-only` flag — load and validate contract without writing any files
- [ ] Add `--dry-run` flag — print what would be generated without writing files
- [ ] Add input validation before generation (check file exists, valid YAML, Pydantic errors surfaced cleanly)
- [ ] Support glob/directory input for batch processing multiple contracts at once
- [ ] Add `--verbose` / `-v` flag for debug output

---

## 3. Rich CLI Output

**Files:** `src/hsl_datacore/cli/main.py`, any generator

Dependencies `rich` and `colorama` are already installed but unused.

### Tasks

- [ ] Replace plain `print()` with `rich.console.Console`
- [ ] Add colored success / warning / error messages
- [ ] Show a summary table of files generated (path, size, type)
- [ ] Surface Pydantic validation errors in a readable format
- [ ] Add a progress spinner for multi-contract batch runs

---

## 4. Project Layout Generator

New module needed: `src/hsl_datacore/generators/project.py`

### Tasks

- [ ] Generate `dbt_project.yml` from contract metadata (project name, profile, model paths)
- [ ] Generate `dbt/macros/` directory with a placeholder macro file
- [ ] Generate `dbt/tests/` directory with a placeholder singular test file
- [ ] Generate `profiles.yml` stub (dev target only)
- [ ] Wire into `io/filesystem.py` → `write_project_files()`
- [ ] Wire into CLI `generate` command (opt-in flag `--full-project`)

---

## 5. dbt SQL Generator Improvements

**File:** `src/hsl_datacore/generators/dbt.py`

### Tasks

- [ ] Handle `accepted_values` quality rule — pass `values` list into dbt test YAML
- [ ] Add column descriptions to `schema.yml` (currently empty `description: ""`)
- [ ] Use `contract.owner` as model meta in `schema.yml`
- [ ] Add `freshness_sla` support when added to contract spec (future)
- [ ] Validate that column names in `quality_rules` actually exist in `schema`

---

## 6. Contract Model Expansion

**File:** `src/hsl_datacore/contracts/models.py`

### Tasks

- [ ] Add `freshness_sla` field (e.g., `max_hours: int`)
- [ ] Add `partitioning` field (partition column + type)
- [ ] Add `db_schema` field (target database schema, separate from `dbt_schema`)
- [ ] Add `owners` list (multiple owners, not just one string)
- [ ] Add `description` field at contract level and per-column level
- [ ] Add `version` field to contract spec itself
- [ ] Validate `layer` is one of known values (`raw`, `staging`, `intermediate`, `mart`)

---

## 7. Test Coverage

**Files:** `tests/`

### Tasks

- [ ] `test_generators_airflow.py` — write tests for:
  - [ ] DAG ID matches `dataset_name`
  - [ ] Schedule matches `source.schedule`
  - [ ] `default_args` block present
  - [ ] Tags included
- [ ] `test_contracts.py` — write tests for:
  - [ ] Contract loads correctly from YAML
  - [ ] Pydantic raises on missing required fields
  - [ ] Invalid layer value raises validation error (once enum added)
  - [ ] `accepted_values` quality rule parses `params` correctly
- [ ] Add test for CLI `generate` command (subprocess or Typer test runner)
- [ ] Add test for `write_project_files()` using `tmp_path` fixture

---

## 8. Example Contracts

**Files:** `examples/contracts/`

### Tasks

- [ ] Add a `postgres` source example contract
- [ ] Add a `kinesis` source example contract
- [ ] Add an example with `accepted_values` quality rule and params
- [ ] Add an example using `freshness_sla` (once added to model)

---

## 9. .gitignore / Repo Hygiene

### Tasks

- [ ] Ensure `examples/generated_project/` is gitignored (generated output should not be committed)
- [ ] Add `__pycache__/` and `.pytest_cache/` to `.gitignore` if not already there

---

## Completion Order (Recommended)

1. **Airflow DAG generator** — highest value gap, core feature
2. **Rich CLI output** — deps already installed, quick win
3. **`--validate-only` + `--dry-run` CLI flags** — needed for API integration later
4. **Test coverage** — airflow tests + contract tests
5. **`accepted_values` dbt fix** — bug-level gap in existing feature
6. **Contract model expansion** — adds fields the roadmap depends on
7. **Project layout generator** — new module, bigger lift
8. **Example contracts** — docs/examples, do last
