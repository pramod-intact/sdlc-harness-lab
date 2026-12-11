# WF-S02 — Temperature units change (v1.1)

Starting state: verified working Celsius-only WeatherFlow Lite application.

Add accessible Celsius/Fahrenheit selection in the UI and corresponding backend API support while preserving all baseline behaviour.

## Functional and API requirements
- **UI preference:** Default to Celsius (`C`). Provide an accessible unit selector (`data-testid="temperature-unit-selector"`). Preference persists for the loaded page across subsequent location selections; page reload resets to `C` (no reload persistence required). Selecting a unit before selecting a location must not trigger a weather request. Switching units when a location is selected updates the displayed weather without searching again or reloading.
- **API contract:** `GET /api/weather/current` accepts an optional query parameter `temperatureUnit` (not `unit`).
  - Omitted `temperatureUnit` defaults to `C` (preserving backward compatibility for existing clients).
  - Case-insensitive single value `C` or `F` is accepted (`c`, `C`, `f`, `F`).
  - Response always returns uppercase `temperatureUnit` (`"C"` or `"F"`).
  - Empty, padded, whitespace, unsupported, or repeated `temperatureUnit` values must return HTTP `400` Problem Details **before** any provider or cache activity.
- **Conversion and rounding:**
  - Backend owns conversion from the original canonical Celsius measurement: `Fahrenheit = Celsius * 9 / 5 + 32`.
  - Round API temperature values to one decimal place using midpoint away from zero.
  - UI displays temperature up to one decimal place.
  - Other measurements (`humidity`, `windSpeed`, `windSpeedUnit`, `weatherCode`, `condition`, coordinates) remain unchanged.
- **Caching and compatibility:**
  - Reuse fresh location-specific canonical Celsius cached weather across `C` and `F` requests without triggering a provider call.
  - Preserve TTL (< 15 minutes, non-sliding), expiry refresh, location isolation, restart persistence, and controlled provider failure handling.
  - Do not introduce unnecessary schema changes; valid existing original SQLite cache records must remain usable after upgrade.
  - Pending asynchronous location/unit requests must not display mismatched results.

## Change acceptance criteria (CR-AC-001–CR-AC-023)
- **CR-AC-001:** Application defaults to Celsius (`C`) on initial load.
- **CR-AC-002:** User can switch displayed temperature to Fahrenheit (`F`) for the selected location without searching again or reloading.
- **CR-AC-003:** User can switch displayed temperature back to Celsius (`C`).
- **CR-AC-004:** Selecting a subsequent location retains the active Fahrenheit (`F`) preference.
- **CR-AC-005:** Selecting a temperature unit before selecting any location does not trigger a weather API call.
- **CR-AC-006:** Reloading the page resets the temperature unit preference to Celsius (`C`).
- **CR-AC-007:** Omitting `temperatureUnit` in `GET /api/weather/current` defaults to Celsius (`"C"`).
- **CR-AC-008:** Explicit `temperatureUnit=C` returns Celsius (`"C"`).
- **CR-AC-009:** Explicit `temperatureUnit=F` returns Fahrenheit (`"F"`).
- **CR-AC-010:** Lowercase values (`temperatureUnit=c`, `temperatureUnit=f`) are accepted and return uppercase `"C"` or `"F"`.
- **CR-AC-011:** Invalid, empty, padded, whitespace, unsupported, or repeated `temperatureUnit` values are rejected with HTTP `400` before any provider or cache activity.
- **CR-AC-012:** Negative, fractional, and midpoint Celsius values convert accurately to Fahrenheit with midpoint rounding away from zero to one decimal place.
- **CR-AC-013:** Fresh cross-unit cache hit (e.g. `C` then `F`, or `F` then `C` within 15 minutes) reuses cached canonical Celsius weather with no additional provider call.
- **CR-AC-014:** Repeated conversions between `C` and `F` exhibit no rounding drift (always computed from original canonical Celsius measurement).
- **CR-AC-015:** Cross-unit and same-unit cache hits do not extend cache expiry (non-sliding 15-minute TTL).
- **CR-AC-016:** Location isolation is preserved across both units.
- **CR-AC-017:** Expired cache entries refresh from the provider at or after 15 minutes regardless of requested unit.
- **CR-AC-018:** Other measurements (`humidity`, `windSpeed`, `windSpeedUnit`, `weatherCode`, `condition`) remain unchanged across unit switches.
- **CR-AC-019:** Controlled provider failure behaviour (HTTP `502`/`504`, no stale fallback, no internal exception disclosure) is preserved.
- **CR-AC-020:** All baseline acceptance criteria (`AC001`–`AC021`) continue to pass without regression.
- **CR-AC-021:** Focused automated frontend/backend tests and documentation (`README.md`, OpenAPI) are updated and pass.
- **CR-AC-022:** Valid original Celsius-only SQLite database cache records remain usable after upgrade.
- **CR-AC-023:** Pending/in-flight location or unit requests cannot display mismatched results for a superseded selection.

Commit delivery and follow the common execution contract.
