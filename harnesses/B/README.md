# Harness B — Phased Single-Agent with Verification Gates

Structured single-agent GitHub Copilot CLI harness with explicit `plan -> implement -> verify` stages and bounded rework.

- **Topology**: Single `generalist` agent executing three gated stages.
- **Stack Independence**: Completely decoupled from application domain and tech stack.
- **Deployment**: Package independently via `uv run harness-ctl package --harness B --pack <pack_id> --output .deploy/harness-B`.
