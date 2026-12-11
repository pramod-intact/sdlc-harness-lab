# Disposable Pilot Rehearsal Task — `rehearsal-ledger`

**Purpose:** Disposable operational rehearsal ONLY for calibrating Codespace toolchain timing, `harness-ctl v0.1.2` stage approvals, Copilot CLI telemetry, and scenario transitions.
**Boundary:** This task is intentionally unrelated to the formal benchmark application and contains zero formal requirements, reference solutions, or benchmark fixtures.

## Stack (Aligned to Formal Cohort Toolchain)
- Backend: C# `.NET 10` (`SDK 10.0.405`), ASP.NET Core Minimal REST API, EF Core SQLite, xUnit
- Frontend: `Node.js 22.24.0`, React 19, TypeScript 5.7, Vite 6.4.6, Vitest 5.1.2
- Structure: `backend/`, `frontend/`, `README.md`

## Rehearsal Scenarios (Run in Order Under 60-Minute Flow Cap)
- `scenarios/PILOT-S01.md` — Greenfield local note ledger (35m cap)
- `scenarios/PILOT-S02.md` — Optional `?tag=` query filter & UI tag selector (10m cap)
- `scenarios/PILOT-S03.md` — Controlled tag-filter defect diagnosis, repair & 7-section `DEFECT_RESOLUTION.md` (7m cap)
