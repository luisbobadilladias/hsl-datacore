# hsl-datacore-ui

The hsl-datacore UI is built on top of the open-source [Data Contract Editor](https://github.com/datacontract/datacontract-editor) by Entropy Data.

It provides:
- A visual editor for ODCS v3.1.0 contracts
- A form-based interface for guided contract creation
- A YAML editor with code completion and real-time validation
- Live testing against data sources (via the embedded datacontract-cli)

---

## Quick Start (no install)

```bash
npx datacontract-editor
```

Then open the local URL it prints.

---

## Docker

```bash
docker run -p 4173:4173 datacontract/editor
```

Then open [http://localhost:4173](http://localhost:4173). `docker compose up` at the repo root starts the same image next to the API.

---

## Hosted

The editor is also available at [https://editor.datacontract.com](https://editor.datacontract.com) — no install needed.

---

## Integration with the hsl-datacore API

Once the API (`packages/api`) is running, you can point the editor's test feature at:

```
POST http://localhost:8000/contracts/validate
POST http://localhost:8000/generate
```

---

## Future Work

- Embed the Data Contract Editor as a component inside a custom Next.js / React app
- Add UI for hsl-datacore's reserved `customProperties` (layer, materialization, dbtSchema, schedule, column-level `pii`)
- Connect generated artifacts preview directly in the UI
