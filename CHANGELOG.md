# Changelog

All notable changes to hsl-datacore. Versions follow [semver](https://semver.org/); client repos pin a tag (`vX.Y.Z`) in `requirements.txt`.

## Unreleased

### Fixed
- `new-client` pins the platform over HTTPS by default (works with the git credential helper); SSH users can pass `--platform-source` or use a git `insteadOf` rule.

## 2.0.0 — 2026-10-18

### Breaking
- **Contracts must be valid ODCS v3.1.0** and are validated against the official JSON Schema on every load: `apiVersion: v3.1.0`, required `version`, `description` object, `team` instead of `owner`/`owners`, `servers` as a list, `logicalType` instead of `type`, `unique: true` and `invalidValues` rules instead of `quality: [{type: unique}]` / `enum`.
- hsl-datacore settings moved from `x_hsl` to reserved `customProperties`: `layer`, `materialization`, `dbtSchema`, `schedule`, `freshnessSlaHours`, `partitionBy`; column-level `pii`.
- Python ≥ 3.10.
- API: invalid uploads return 422 with `detail: {message, errors: [...]}`; generate responses include `dbt_sources_yaml`.

### Added
- Client repos: `client.yml`, `new-client`, `validate`; `generate` / `docs` accept a client directory and apply its `defaults`.
- `docs` command: data dictionary (Markdown) and personal-data inventory (CSV).
- Generator plugin registry (`hsl_datacore.generators` entry points) and `generate --target`.
- dbt tests from `primaryKey`, `nullValues` / `duplicateValues` rules.
- CI: lint, tests on 3.10 / 3.13, `dbt compile` of generated example project.

### Fixed
- Generated dbt models compile: `source()` no longer wrapped in `{% raw %}`, and `sources.yml` is generated.
- `hsl-datacore generate <path>` works as documented.
- `--validate-only` exits 1 on invalid contracts; `POST /contracts/validate` works without `datacontract-cli`.
- CLI error messages containing `[...]` are no longer swallowed by Rich markup.

## 1.0.0

Initial release: ODCS-like contracts → dbt model, schema tests, Airflow DAG; CLI; FastAPI service.
