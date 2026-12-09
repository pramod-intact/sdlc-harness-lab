# Architecture & Operating Model

## 1. Separation of Concerns
- **Authoring (Cursor)**: Builds and maintains harnesses (`A`–`D`), policies, agents, controller, and benchmark application packs in `sdlc-harness-lab`.
- **Execution (GitHub Copilot CLI in Linux Codespaces)**: Executes a single independently deployed harness bundle (`harness/`) paired with a read-only, byte-identical application pack (`application-pack/`) against an isolated target workspace.
- **Measurement (SDLC Bench v0.1.0)**: Evaluates workspace outputs and artifacts independently. SDLC Bench v0.1.0 is external and must never be modified.

## 2. Harness Progression (`A`–`D`)
All four harnesses are application- and technology-stack-independent:
- **Harness A**: Single `generalist` agent, single `execute` stage (baseline).
- **Harness B**: Single `generalist` agent, three gated stages (`plan -> implement -> verify`).
- **Harness C**: Role-separated `planner -> implementer -> verifier` with structured handoffs.
- **Harness D**: Full governed `planner -> implementer -> reviewer -> verifier` with independent engineering/security audit gates and bounded remediation loops.

## 3. Independent Deployment
`uv run harness-ctl package --harness <A|B|C|D> --pack <pack_id> --output <dir>` exports:
1. `harness/`: Only the selected harness plus its referenced `shared/`, `agents/`, and `policies/`.
2. `application-pack/`: Byte-identical copy of the supplied benchmark pack.
3. `deployment-manifest.json`: Cryptographic SHA-256 verification of every pack file so A–D parity is auditable.
