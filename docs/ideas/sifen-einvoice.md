# Idea: SIFEN e-invoice analytics package

**Status:** idea only — not on the roadmap, may never be built.

A standard model package built once and sold to many clients: Paraguay's SIFEN / e-Kuatia electronic invoice XML → standard models → standard dashboard, with very little per-client customization. Most clients already generate this data, and it carries customers, products, amounts and IVA.

## Sketch

- **Connector `sifen_xml`:** parse DE XMLs into `raw.sifen_documents` and `raw.sifen_items`; incremental and idempotent, keyed by the 44-digit CDC.
- **Fields (from memory of the SIFEN technical manual — verify against real XMLs):** `gTimb/iTiDE` document type, `dFeEmiDE` issue date, issuer and receiver RUC and name, items (`dDesProSer`, `dCantProSer`, `dPUniProSer`, `dTasaIVA`), totals (`dTotGralOpe`, `dIVA10`, `dIVA5`).
- **Models:** `stg_sifen__documents`, `stg_sifen__items` (credit notes negated) → `dim_customers`, `dim_products`, `fct_invoice_lines`, `fct_sales_daily`, `fct_iva_monthly`.
- **PII:** receiver name and RUC/CI of natural persons tagged — a natural first Ley 7593 inventory.

## Open questions

- Where do clients' XMLs come from: invoicing-system export folder/SFTP, email, Google Drive, or SIFEN query services?
- Cancellations: XML alone doesn't show cancelled documents; needs SIFEN events or query services.
