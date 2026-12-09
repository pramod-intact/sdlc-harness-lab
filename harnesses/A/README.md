# Harness A — Baseline Single-Agent

Minimal GitHub Copilot CLI SDLC harness serving as the baseline control.

- **Topology**: Single `generalist` agent in a single `execute` stage.
- **Stack Independence**: No application- or technology-specific instructions; application pack is supplied separately at deployment.
- **Deployment**: Package independently via `uv run harness-ctl package --harness A --pack <pack_id> --output .deploy/harness-A`.
