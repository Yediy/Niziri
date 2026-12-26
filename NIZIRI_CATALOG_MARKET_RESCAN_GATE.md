# Niziri private catalog and repeat-scan readiness

The exact committed Wave 1B pack includes 11 formulations sourced from manufacturer ingredient disclosures (CeraVe and The Ordinary, captured 2026-09-18). This is historical captured evidence, not a fresh verification of current formulation, retailer availability, price, efficacy, or clinical safety. Do not publish fictional test products or claim a complete Sephora/Ulta/French/Korean matrix.

## Fix

All 11 Wave 1B formulations are jurisdiction `us`. Analysis orchestration previously always called matching using its default `global`, so these US entries could not enter recommendations even after the real catalog pack had been published. Both synchronous and worker computation now use `CATALOG_MARKET_OR_REGION`, default `global`. Configure `us` only for an explicitly US-scoped deployment that has reviewed the real data and verified scope. It is not inferred from infrastructure location, IP, or account geography; unsupported values fail configuration validation. No changes to formulation publication or ingredient/routine safety gates. No external service or production variable has been changed.

The deliberate `us` mode matches exactly published US formulations, with existing separately explicit global fallback; `global` only matches global entries. Category keys remain literal (generic serum/exfoliant evidence must not be treated as proof of a specific active or product type).

## Verified on disposable DB and Redis

`backend/tests/integration/test_private_catalog_rescan.py`: 3 passing cases, four authenticated private photo scans using the public-domain committed Grace Hopper fixture; real FastAPI HTTP transport, restricted runtime role, PostgreSQL 17.12, Redis, actual queue claim and actual MediaPipe/OpenCV worker; only image object storage was in-memory. Synthetic user with fragrance allergy receives a compatible fictional moisturizer without the known fragrance formulation; real safety/provenance data persists. Repeat scans have distinct IDs, newest-first paginated history, prior results unchanged and another account's history empty / direct access 404. Raw upload storage is empty after completed jobs. Real Wave 1B pack imported and published through the catalog-admin role on a disposable DB. Global mode returned category-only guidance; deliberate US mode returned actual published formulations with persisted product provenance. Invalid configuration rejected. No real customer photo/account or provider contact.

## Remaining gates

Public output remains disabled. Before any live recommendation deployment, choose and enforce target market, audit exact current ingredient/source evidence, configure the dedicated catalog-admin role and import the reviewed pack through the normal gated operator workflow (dry-run first), and verify the actual target release. No production import or paid deployment occurred. The test pack is not sufficient to establish broad product suitability, medical efficacy or complete matrix coverage.

History is stored analysis-by-analysis; a repeated upload is not a medical outcome test. The backend exposes per-result quality and eligibility, scores and metrics, not a pairwise comparison/trend model. Mobile has read-only history already. Do not present automatic 45/60/90-day trend judgments, improvement claims, or progress charts as implemented or validated.
