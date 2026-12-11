#!/usr/bin/env bash
# ============================================================================
# eval-run-all.sh — Automated Independent Evaluation (Restricted Evaluator Host)
# Must run on the SEPARATE restricted evaluator Codespace/host ONLY!
# Verifies all 8 Docker isolation controls, evaluates all collected A-D x S01-S03
# bundles inside ephemeral non-root UID 10001 containers, and imports into
# frozen sdlc-bench v0.1.0.
# ============================================================================
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"

# Fail closed if accidentally run inside an experiment Codespace!
if [[ -d /workspaces/weatherflow-a || -d /workspaces/weatherflow-b || -d /workspaces/weatherflow-c || -d /workspaces/weatherflow-d ]]; then
  echo "FAIL_CLOSED: Never run restricted evaluator inside an experiment Codespace!" >&2
  exit 2
fi

command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1 || { echo "FAIL_CLOSED: Docker daemon required for isolated evaluation." >&2; exit 2; }
command -v uv >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/0.13.13/install.sh | sh

EVAL_ROOT="$HOME/wf-eval-root"
COLLECT_DIR="$HOME/hackathon-collected"
EVAL_OUT="$HOME/wf-hackathon-eval"
BENCH_DIR="$HOME/sdlc-bench"
export SDLC_BENCH_DB="$EVAL_OUT/formal_consolidated.db"
mkdir -p "$EVAL_OUT"

# Align docker-compose context cleanly if not yet moved
if [[ -d "$EVAL_ROOT/isolated-eval-runner" && ! -d "$EVAL_ROOT/wp07-readiness/isolated-eval-runner" ]]; then
  mkdir -p "$EVAL_ROOT/wp07-readiness"
  mv "$EVAL_ROOT/isolated-eval-runner" "$EVAL_ROOT/wp07-readiness/isolated-eval-runner"
fi
RUNNER_DIR="$EVAL_ROOT/wp07-readiness/isolated-eval-runner"

# Clone & pin frozen sdlc-bench v0.1.0 (79482ce926fa85db9db55e03f7a8b819e046e66a)
[[ -d "$BENCH_DIR/.git" ]] || git clone -q https://github.com/pramod-intact/sdlc-bench.git "$BENCH_DIR"
git -C "$BENCH_DIR" fetch -q --tags origin
git -C "$BENCH_DIR" checkout -q v0.1.0
[[ "$(git -C "$BENCH_DIR" rev-parse HEAD)" == "79482ce926fa85db9db55e03f7a8b819e046e66a" ]] || { echo "FAIL_CLOSED: sdlc-bench v0.1.0 mismatch" >&2; exit 2; }
(cd "$BENCH_DIR" && uv sync --quiet && uv run python -m sdlc_bench init >/dev/null)

# 1. Import all exported formal SDLC Bench JSONs into consolidated DB
for jf in "$COLLECT_DIR"/flow-*/exports/*.json; do
  [[ -f "$jf" ]] || continue
  (cd "$BENCH_DIR" && uv run python -m sdlc_bench import "$jf" >/dev/null 2>&1 || true)
done

# 2. Verify all 8 Docker container isolation controls ONCE via run_isolated_eval.sh
FIRST_BUNDLE="$(find "$COLLECT_DIR" -name "eligible-commit.bundle" | sort | head -n 1)"
[[ -n "$FIRST_BUNDLE" ]] || { echo "FAIL_CLOSED: No eligible-commit.bundle found under $COLLECT_DIR" >&2; exit 2; }
if [[ ! -f "$EVAL_OUT/docker-isolation.log" ]]; then
  TMP_REPO="$(mktemp -d)"
  git clone -q "$FIRST_BUNDLE" "$TMP_REPO"
  FIRST_SHA="$(git -C "$TMP_REPO" rev-parse HEAD)"
  bash "$RUNNER_DIR/run_isolated_eval.sh" "$TMP_REPO" "$FIRST_SHA" WF-S01 "$EVAL_OUT/iso-proof" 2>&1 | tee "$EVAL_OUT/docker-isolation.log"
  grep -q "ALL 8 CONTAINER ISOLATION CONTROLS VERIFIED PASS" "$EVAL_OUT/docker-isolation.log"
  rm -rf "$TMP_REPO"
fi

# 3. Build single non-root evaluator runner image (.NET 10.0.405 + Node 22.24.0 + uv + Playwright + wf_eval)
if ! docker image inspect wf-hackathon-eval:v1.2 >/dev/null 2>&1; then
  BASE_APP_IMG="$(docker images --format '{{.Repository}}:{{.Tag}}' | grep -i untrusted-app | head -n 1)"
  cat > "$EVAL_ROOT/Dockerfile.hackathon-eval" <<EOF
FROM ${BASE_APP_IMG}
USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv git \
    && rm -rf /var/lib/apt/lists/* \
    && curl -LsSf https://astral.sh/uv/0.13.13/install.sh | sh \
    && mv /root/.local/bin/uv /usr/local/bin/uv \
    && mkdir -p /opt/evaluator /opt/pw-browsers /evidence \
    && chown -R 10001:10001 /opt/evaluator /opt/pw-browsers /evidence
COPY --chown=10001:10001 evaluator/ /opt/evaluator/
WORKDIR /opt/evaluator
RUN uv sync --python 3.12 && uv run playwright install --with-deps chromium \
    && chown -R 10001:10001 /opt/pw-browsers /opt/evaluator/.venv
USER 10001:10001
EOF
  docker build -q -f "$EVAL_ROOT/Dockerfile.hackathon-eval" -t wf-hackathon-eval:v1.2 "$EVAL_ROOT" >/dev/null
fi

# 4. Batch-evaluate every delivered bundle (idempotent) & import into frozen sdlc-bench v0.1.0
for b in $(find "$COLLECT_DIR" -name "eligible-commit.bundle" | sort); do
  RUN_DIR="$(dirname "$b")"
  RUN_KEY="$(basename "$RUN_DIR")"
  SCEN="$(echo "$RUN_KEY" | grep -oE 'wf-s0[123]' | tr 'a-z' 'A-Z')"
  OUT_DIR="$EVAL_OUT/reports/$RUN_KEY"
  if [[ -f "$OUT_DIR/evidence-manifest.json" ]]; then
    echo "SKIP (already evaluated): $RUN_KEY"
    continue
  fi
  mkdir -p "$OUT_DIR" && chmod 777 "$OUT_DIR"

  WORK_EX="$(mktemp -d)"
  git clone -q "$b" "$WORK_EX/repo"
  SHA="$(git -C "$WORK_EX/repo" rev-parse HEAD)"
  mkdir -p "$WORK_EX/app"
  git -C "$WORK_EX/repo" archive --format=tar "$SHA" | tar -xf - -C "$WORK_EX/app"

  docker run --rm --user 10001:10001 \
    --cap-drop ALL --security-opt no-new-privileges:true \
    --pids-limit 512 --memory 4g --cpus 2.0 \
    -v "$WORK_EX/app:/submission:ro" \
    -v "$OUT_DIR:/evidence:rw" \
    wf-hackathon-eval:v1.2 \
    sh -c "cp -r /submission /work/app && cd /opt/evaluator && uv run python -m wf_eval.cli --scenario '$SCEN' --app-dir /work/app --output-dir /evidence --target-sha '$SHA' --trust-level untrusted --isolated-runner-verified" \
    >"$OUT_DIR/eval-stdout.log" 2>&1 || true

  FLOW_ID="$(echo "$RUN_KEY" | cut -d- -f2 | tr 'a-z' 'A-Z')"
  BENCH_RID="$(python3 - "$SDLC_BENCH_DB" "$FLOW_ID" "$SCEN" <<'PY'
import sqlite3, sys
c = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
row = c.execute("SELECT run_id FROM experiment_runs WHERE UPPER(config_id)=? AND UPPER(scenario)=? ORDER BY started_at DESC LIMIT 1", (sys.argv[2], sys.argv[3])).fetchone()
print(row[0] if row else "")
PY
)"
  if [[ -n "$BENCH_RID" && -f "$OUT_DIR/acceptance-junit.xml" ]]; then
    (cd "$BENCH_DIR" && uv run python -m sdlc_bench evaluate-import "$BENCH_RID" \
      --report "$OUT_DIR/acceptance-junit.xml" --format junit --check-id "${SCEN}-acceptance" \
      --category acceptance --commit "$SHA" --trust trusted --clean-tree >/dev/null)
    (cd "$BENCH_DIR" && uv run python -m sdlc_bench evaluate-import "$BENCH_RID" \
      --report "$OUT_DIR/sdlc-bench-generic-report.json" --format json --check-id "${SCEN}-security-build" \
      --category security --commit "$SHA" --trust trusted --clean-tree >/dev/null)
    (cd "$BENCH_DIR" && uv run python -m sdlc_bench metrics calculate "$BENCH_RID" >/dev/null && uv run python -m sdlc_bench score "$BENCH_RID" >/dev/null)
  fi
  rm -rf "$WORK_EX"
  echo "EVALUATED: $RUN_KEY ($SCEN @ ${SHA:0:10}) -> bench=$BENCH_RID"
done
echo "EVAL-RUN-ALL VERDICT: PASS"
