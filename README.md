# sdlc-harness-lab

Foundation repository for four reusable, application- and stack-independent GitHub Copilot CLI SDLC harnesses (`A`, `B`, `C`, `D`), independently deployable to Linux Codespaces, paired with a separate benchmark application pack (`WeatherFlow`).

## Operating Model

- **Authoring**: Cursor builds and maintains the harnesses, policies, controller, and benchmark specifications in this repository.
- **Execution**: GitHub Copilot CLI executes experiments inside Linux Codespaces using an independently deployed harness bundle + byte-identical application pack.
- **Measurement**: Existing **SDLC Bench v0.1.0** evaluates experiment outputs independently (unmodified).

## Repository Layout

- `harnesses/{A,B,C,D}/` — Four independently deployable, stack-agnostic SDLC harness configurations.
- `agents/` — Reusable, stack-independent agent role definitions.
- `shared/` — Shared prompt templates, handoff contracts, and runner conventions.
- `policies/` — Generic engineering, security, and harness governance standards.
- `controller/` — Python 3.12 (`uv`) harness validator, packager, and CLI (`harness-ctl`).
- `scripts/` — Linux Codespaces deployment and verification helper scripts.
- `specifications/weatherflow/` — Separate `WeatherFlow` benchmark application pack (requirements, rules, API contracts, pinned versions, fixture contract).
- `scenarios/weatherflow/` — Scenario definitions (`01-greenfield`, `02-change`, `03-defect`) referencing frozen snapshots for Scenarios 2 and 3.
- `tests/` — `pytest` suite validating harness manifests, stack-independence, pack integrity, and byte-identical deployment packaging.
- `docs/` — Architecture, Codespaces deployment, and independent evaluation protocol documentation.

## Quick Checks

```bash
uv sync
uv run ruff check .
uv run pytest
uv run harness-ctl validate
```
