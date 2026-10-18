# Vendored ODCS schema

`odcs-json-schema-v3.1.0.json` is the official Open Data Contract Standard v3.1.0 JSON Schema,
copied unmodified from https://github.com/bitol-io/open-data-contract-standard (`schema/`),
licensed Apache 2.0 by the Bitol project (LF AI & Data).

`contracts/loader.py` validates every contract against it. To upgrade, replace the file and
update `ODCS_SCHEMA_FILE` in the loader.
