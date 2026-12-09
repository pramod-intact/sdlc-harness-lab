# Harness C — Multi-Agent Role-Separated

Role-separated GitHub Copilot CLI harness splitting specification planning, implementation, and verification across dedicated agents.

- **Topology**: `planner` -> `implementer` -> `verifier` with structured handoff envelopes.
- **Stack Independence**: Completely decoupled from application domain and tech stack.
- **Deployment**: Package independently via `uv run harness-ctl package --harness C --pack <pack_id> --output .deploy/harness-C`.
