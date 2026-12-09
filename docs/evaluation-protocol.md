# Independent Evaluation Protocol

## 1. Byte-Identical Application Pack Parity
- The benchmark application pack (e.g., `weatherflow`) is supplied separately at deployment and must have an identical `pack_sha256` across Harnesses `A`, `B`, `C`, and `D`.
- Harnesses must contain zero application- or stack-specific rules, prompts, or dependencies.

## 2. Scenario Baseline Isolation
- **Scenario 1 (`01-greenfield`)**: Starts from an empty workspace.
- **Scenario 2 (`02-change`)**: Starts from a frozen common reference snapshot (`weatherflow-ref-v1.0.0-clean`). Never derived from Scenario 1 output.
- **Scenario 3 (`03-defect`)**: Starts from a frozen common reference snapshot (`weatherflow-ref-v1.0.0-cache-defect`). Never derived from Scenario 1 output.

## 3. Deterministic Fixtures vs. Live API Checks
- Deterministic scoring across `A`–`D` injects identical wire-compatible mock provider fixtures via `WEATHERFLOW_FORECAST_BASE_URL` and `WEATHERFLOW_GEOCODING_BASE_URL`.
- Live Open-Meteo API checks run separately as non-scoring smoke tests and require eligible non-commercial usage under Open-Meteo's CC BY 4.0 license.
