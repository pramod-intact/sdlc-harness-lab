# Harness D — Governed Multi-Agent with Independent Review

Full governed GitHub Copilot CLI SDLC harness combining role separation with an independent engineering/security review gate and strict evidence capture.

- **Topology**: `planner` -> `implementer` -> `reviewer` -> `verifier` with bounded remediation loops.
- **Stack Independence**: Completely decoupled from application domain and tech stack.
- **Deployment**: Package independently via `uv run harness-ctl package --harness D --pack <pack_id> --output .deploy/harness-D`.
