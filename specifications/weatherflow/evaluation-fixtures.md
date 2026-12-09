# WeatherFlow Evaluation Fixture Contract

Independent evaluation (SDLC Bench v0.1.0) MUST evaluate harnesses `A`, `B`, `C`, and `D` against **identical deterministic provider fixtures**, with live Open-Meteo API checks kept strictly separate.

## 1. Deterministic Endpoint Injection
- Backend MUST read provider base URLs from configuration/environment variables:
  - `WEATHERFLOW_FORECAST_BASE_URL` (default: `https://api.open-meteo.com/v1`)
  - `WEATHERFLOW_GEOCODING_BASE_URL` (default: `https://geocoding-api.open-meteo.com/v1`)
- No code edits or recompilation may be required to switch between the deterministic fixture server and live Open-Meteo endpoints.

## 2. Required Deterministic Fixture Scenarios
The external evaluator supplies a wire-compatible mock HTTP server implementing Open-Meteo's `/v1/search` (geocoding) and `/v1/forecast` (weather) routes covering:
1. **FIX-001 (Valid City Search)**: Deterministic results for London (`51.5072, -0.1276`), Tokyo (`35.6762, 139.6503`), and Sydney (`-33.8688, 151.2093`).
2. **FIX-002 (Empty Search)**: Valid query with no matches returns empty `results: []`.
3. **FIX-003 (Distinct Location Forecasts)**: Distinct, non-overlapping temperatures/conditions per city so cache collisions are immediately detectable.
4. **FIX-004 (Rate Limit — HTTP 429)**: Provider returns `429 Too Many Requests`.
5. **FIX-005 (Timeout)**: Provider delays beyond configured `HttpClient` timeout.
6. **FIX-006 (Malformed JSON)**: Provider returns truncated/invalid JSON or missing required arrays.
7. **FIX-007 (Stale Cache Boundary)**: Clock/cache-age test verifying `<=15m` fresh hit, `>15m..<=24h` stale fallback on provider failure, and `>24h` error response.

## 3. Separate Live API Verification
- Live Open-Meteo checks run only in a dedicated, opt-in smoke-check stage outside deterministic scoring.
- Live checks MUST respect Open-Meteo's CC BY 4.0 non-commercial free-tier terms and rate limits.
