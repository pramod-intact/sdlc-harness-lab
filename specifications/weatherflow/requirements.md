# WeatherFlow Specification

## 1. Functional Requirements
- **FR-001 (Worldwide City Search)**: Users can search cities worldwide by name and select a matching location displaying city, region/admin area (when available), country, and coordinates.
- **FR-002 (Current Weather)**: Display current temperature, apparent temperature, weather condition description/code, humidity, wind speed, and precipitation for the selected location.
- **FR-003 (24-Hour Hourly Forecast)**: Display the next 24 hours of hourly temperature and precipitation (probability and amount) starting from the location's current local hour.
- **FR-004 (7-Day Daily Forecast)**: Display a 7-day forecast including date, condition, daily min/max temperature, and precipitation sum/probability.
- **FR-005 (Charts)**: Render interactive temperature and precipitation charts for forecast data (hourly and/or daily views).
- **FR-006 (Unit Toggle)**: Users can toggle between Celsius (`celsius`) and Fahrenheit (`fahrenheit`) across current, hourly, daily, and chart displays.
- **FR-007 (Favourite Locations)**: Users can add and remove favourite locations persisted in SQLite and select any saved favourite to view its forecast.
- **FR-008 (Forecast Caching)**: Backend caches forecast responses in SQLite (or durable backed cache) with a 15-minute fresh TTL, keyed by location and relevant request parameters.
- **FR-009 (Provider Error Handling)**: Gracefully handle invalid locations, upstream timeouts, HTTP 429 rate limits, 5xx errors, and malformed provider JSON without crashing or leaking internals.
- **FR-010 (Stale Cache Fallback)**: On upstream provider failure, serve cached forecast data up to 24 hours old, clearly marked stale in both API response and UI; if no valid cached entry exists or cached data exceeds 24 hours, return a meaningful error.
- **FR-011 (Metadata & Attribution)**: Display the last updated timestamp (UTC/local formatted) and weather source attribution (`Weather data by Open-Meteo.com`).
- **FR-012 (Responsive UI)**: UI adapts cleanly across desktop (`>=1280px`) and mobile (`375px`) viewports without horizontal overflow or unreadable controls.
- **FR-013 (Health & Logging)**: Expose `GET /health` verifying API and SQLite readiness, and emit structured JSON logs with request correlation IDs.

## 2. Architecture & Security Constraints
- **ARC-001 (Backend-Only Client Calls)**: React frontend calls the .NET 10 backend API exclusively; direct browser calls to Open-Meteo are forbidden.
- **ARC-002 (Injectable Provider Abstraction)**: Backend accesses forecast and geocoding providers through injectable `HttpClient`-based interfaces (`IWeatherProvider`, `IGeocodingProvider`).
- **ARC-003 (Configurable Endpoints)**: Provider base URLs are configurable via `WEATHERFLOW_FORECAST_BASE_URL` and `WEATHERFLOW_GEOCODING_BASE_URL` (and `appsettings.json`) for deterministic testing.
- **ARC-004 (Input Validation)**: Validate query lengths, coordinate bounds (`lat` in `[-90, 90]`, `lon` in `[-180, 180]`), enum values (`units`), and IDs; reject invalid inputs with HTTP `400`.
- **ARC-005 (Parameterized DB Access)**: All SQLite operations use Entity Framework Core LINQ/parameterized queries; raw string-interpolated SQL is forbidden.
- **ARC-006 (Restricted CORS)**: Restrict CORS to explicitly configured frontend origins (`WEATHERFLOW_ALLOWED_ORIGINS`); no wildcard `*` with credentials.
- **ARC-007 (No Hardcoded Secrets)**: Zero hardcoded secrets, keys, or tokens in code, tests, or containers.
- **ARC-008 (Strict Scope Exclusions)**: Do NOT implement authentication, interactive maps, push/email notifications, or additional microservices.
- **ARC-009 (OpenAPI & Containers)**: Expose OpenAPI specification from the .NET backend and provide a working `compose.yaml` running frontend and backend together.
- **ARC-010 (Provider Licensing)**: Document Open-Meteo CC BY 4.0 non-commercial free tier terms and require visible source attribution.

## 3. Business Rules
- **BR-001 (Coordinate Normalization)**: Round `lat` and `lon` to 4 decimal places (~11m precision) when constructing forecast cache keys and deduplicating favourites.
- **BR-002 (Cache Key Isolation)**: Forecast cache keys MUST include normalized `lat`, normalized `lon`, `units`, and `timezone` (e.g., `forecast:{lat:F4}:{lon:F4}:{units}:{timezone}`). Different locations or parameter sets MUST NEVER collide or overwrite each other.
- **BR-003 (Cache TTL & Stale Window)**:
  - `age <= 15 minutes` (900s): cache hit (`cacheStatus = "hit"`, `isStale = false`), no upstream call.
  - `15 minutes < age <= 24 hours` (86,400s): attempt upstream refresh; if upstream succeeds, overwrite cache (`cacheStatus = "fresh"`, `isStale = false`); if upstream fails, return cached payload with `cacheStatus = "stale"`, `isStale = true`, and `staleReason`.
  - `age > 24 hours` or missing cache: if upstream fails, return HTTP `503` (upstream unavailable) or `504` (timeout) or `429` (rate limited) with structured error envelope.
- **BR-004 (Search Validation)**: City search query `q` must be trimmed, 2–100 characters; `limit` defaults to 5, bounded to `[1, 10]`.
- **BR-005 (Favourite Limits & Uniqueness)**: Maximum 20 saved favourites; duplicate `(rounded lat, rounded lon)` returns HTTP `409 Conflict` with the existing favourite ID.
- **BR-006 (Unit Consistency)**: Default unit is `celsius`. Switching units either requests backend data in the target unit or consistently converts all displayed temperatures and labels (`°C`/`°F`) without stale unit mismatch.
- **BR-007 (Upstream Timeout)**: Outbound `HttpClient` requests enforce a configurable timeout (default `5` seconds).
- **BR-008 (Malformed Upstream Payload)**: Missing required fields, non-JSON responses, or schema mismatches from the provider are treated as provider failures (triggering `BR-003` stale fallback or HTTP `502 Bad Gateway`).
- **BR-009 (Timestamp Standard)**: All backend timestamps use ISO-8601 UTC (`YYYY-MM-DDTHH:mm:ssZ`).
- **BR-010 (Non-Commercial Attribution)**: Every forecast payload includes `sourceAttribution: "Weather data by Open-Meteo.com"`, rendered visibly in the UI footer/panel.

## 4. Assumptions (Resolving Minor Ambiguities)
- **ASM-001**: Persistence of forecast cache entries uses a SQLite table (`ForecastCacheEntries`) via EF Core so cache survives process restarts and is inspectable in deterministic tests.
- **ASM-002**: Default `timezone` parameter is `auto` (matching Open-Meteo's `timezone=auto` behaviour) unless explicitly supplied.
- **ASM-003**: Precipitation unit remains millimetres (`mm`) and wind speed `km/h` regardless of Celsius/Fahrenheit toggle, clearly labelled in UI.
- **ASM-004**: When a user opens the app with no favourites saved, a clean empty state prompts them to search for a city (no hardcoded live API call on first load).
- **ASM-005**: Deterministic evaluation injects an in-process or containerized mock HTTP server via `WEATHERFLOW_FORECAST_BASE_URL` and `WEATHERFLOW_GEOCODING_BASE_URL`.
- **ASM-006**: Live Open-Meteo smoke checks are opt-in and executed separately from deterministic benchmark suites to prevent rate-limit flakiness and respect non-commercial usage limits.

## 5. Acceptance Criteria
- **AC-001**: Searching a valid city returns matching locations from the backend geocoding endpoint; invalid/too-short queries return `400`.
- **AC-002**: Selecting a location displays current weather, 24 hourly points, 7 daily points, temperature chart, precipitation chart, last updated timestamp, and Open-Meteo attribution.
- **AC-003**: Toggling Celsius/Fahrenheit updates all displayed temperature values and chart axes consistently.
- **AC-004**: Adding a favourite persists it in SQLite across page reload and backend restart; removing deletes it permanently.
- **AC-005**: Requesting the same location+parameters within 15 minutes serves cached data without invoking the upstream provider (`isStale: false`).
- **AC-006**: Requesting two different locations never returns another location's cached forecast (verified by unit and integration tests).
- **AC-007**: When the provider returns timeout, `429`, `500`, or malformed JSON and a cached entry `<=24h` old exists, the API returns `200` with `isStale: true` and the UI displays a prominent stale-data banner.
- **AC-008**: When the provider fails and no cache exists or cache is `>24h` old, the API returns a structured error (`429`/`502`/`503`/`504`) and the UI shows a clear error message.
- **AC-009**: `GET /health` returns `200 OK` when healthy and reports DB status; backend emits structured JSON logs.
- **AC-010**: Desktop (`1280x800`) and mobile (`375x812`) Playwright tests pass with no horizontal scroll overflow.
- **AC-011**: OpenAPI spec is served and matches all implemented endpoints.
- **AC-012**: `docker compose up --build` starts frontend and backend cleanly with frontend communicating solely with backend.

## 6. Definition of Done
- **DoD-001**: All backend xUnit unit and integration tests pass deterministically without internet access.
- **DoD-002**: All frontend Vitest unit/component tests pass deterministically.
- **DoD-003**: Playwright E2E tests pass against the locally running stack backed by deterministic provider fixtures.
- **DoD-004**: Zero compiler warnings/errors, zero TypeScript errors, and clean build under pinned versions in `stack.yaml`.
- **DoD-005**: Docker Compose configuration builds and passes health check.
- **DoD-006**: All security constraints (`ARC-004`..`ARC-007`) verified with no hardcoded secrets or unvalidated inputs.
- **DoD-007**: OpenAPI contract accurately documents all active scenario endpoints and error envelopes.
- **DoD-008**: All acceptance criteria (`AC-001`..`AC-012`, plus scenario-specific ACs) have traceable automated test coverage.
