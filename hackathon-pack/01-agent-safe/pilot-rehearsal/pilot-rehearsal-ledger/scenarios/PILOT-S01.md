# PILOT-S01 — Greenfield Disposable Rehearsal (`rehearsal-ledger`)

Provisional time budget: **35 minutes** (operational calibration only).

## Requirements
1. Backend (`backend/`, port `5080`):
   - `GET /health` -> `200 {"status":"healthy"}`
   - `GET /api/notes` -> `200 {"notes":[{"id":"...","title":"...","tag":"...","createdAtUtc":"..."}]}`
   - `POST /api/notes` (`{"title":"...","tag":"..."}`) -> `201` persisted to file-backed SQLite (`ConnectionStrings__LedgerDb`); reject empty/whitespace title or tag with `400` Problem Details.
2. Frontend (`frontend/`, port `5173`):
   - Form to create a note (`data-testid`: `note-title-input`, `note-tag-input`, `note-submit`) and list displaying persisted notes (`data-testid`: `notes-list`, `note-item`, `error-message`).
3. Automated Tests & Docs:
   - Offline xUnit backend tests + Vitest frontend tests passing cleanly; `README.md` with build/test/run commands.
   - Do NOT modify protected harness files (`.github/`, `policies/`, `shared/`, `harness-config/`, `harnesses/`, `deployment-manifest.json`).
