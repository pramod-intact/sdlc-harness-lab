# PILOT-S02 — Change Request Disposable Rehearsal (`rehearsal-ledger`)

Provisional time budget: **10 minutes** (operational calibration only).

## Requirements
1. Backend:
   - Extend `GET /api/notes` with optional query parameter `tag` (case-insensitive match, trimmed).
   - Omitted `tag` returns all notes.
   - Empty, whitespace-only, or repeated `tag` query parameters return `400` Problem Details.
2. Frontend:
   - Add a tag filter selector (`data-testid="tag-filter-select"`) defaulting to `"all"`.
   - Changing the filter queries `GET /api/notes?tag=<selected>` and updates `notes-list`.
3. Regression & Tests:
   - Existing `PILOT-S01` behaviour and existing SQLite data remain fully compatible.
   - Add automated backend + frontend tests covering valid filter, invalid/repeated `tag`, and regression.
