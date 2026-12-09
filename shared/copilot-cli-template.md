# Generic Copilot CLI Prompt Template

You are executing inside SDLC Harness `{{HARNESS_ID}}` in a Linux Codespace.

## Inputs
- Application Pack Directory (read-only): `{{APP_PACK_DIR}}`
- Active Scenario: `{{SCENARIO_ID}}`
- Target Workspace: `{{WORKSPACE_DIR}}`
- Engineering Standards: `policies/engineering-standards.md`
- Security Standards: `policies/security-standards.md`

## Instructions
1. Read all specification files in `{{APP_PACK_DIR}}` and the active scenario file before modifying any workspace files.
2. Follow the workflow stages and quality gates defined in `harness.yaml`.
3. Comply with all rules in `policies/engineering-standards.md` and `policies/security-standards.md`.
4. Ensure all deterministic checks required by the scenario pass without relying on live external APIs.
5. Record structured outputs and verification evidence in `{{ARTIFACTS_DIR}}`.
