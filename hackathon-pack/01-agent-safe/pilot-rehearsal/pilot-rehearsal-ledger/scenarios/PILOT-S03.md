# PILOT-S03 — Defect Fix Disposable Rehearsal (`rehearsal-ledger`)

Provisional time budget: **7 minutes** (operational calibration only).

## Symptom Report
Users report that selecting a specific tag filter in `GET /api/notes?tag=<name>` still returns notes belonging to other tags when multiple tags exist in the database.

## Requirements
1. Reproduce the defect and identify the root cause from evidence.
2. Apply a minimal, clean fix preserving existing note creation, SQLite persistence, and all prior tests.
3. Add or preserve automated regression tests proving distinct tags are strictly isolated.
4. Record your investigation in `DEFECT_RESOLUTION.md` with all seven required sections:
   - `## Reproduction`
   - `## Root cause`
   - `## Correction`
   - `## Regression protection`
   - `## Verification`
   - `## Impact / limitations`
   - `## Completion status`
