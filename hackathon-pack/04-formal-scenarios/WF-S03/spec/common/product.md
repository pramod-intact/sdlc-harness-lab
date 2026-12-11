# Product specification v1.0
WeatherFlow Lite is a responsive single-page current-weather application for everyday users.
## Functional requirements
- FR001–007: Explicit city search; trim and validate 2–100 characters; backend search; up to 10 results in provider order; show city, region when available and country; select a result; show empty results clearly. Support international names.
- FR008–015: Retrieve current weather on selection; identify selected location; Celsius temperature up to one decimal, readable condition (unknown fallback), integer humidity %, wind km/h up to one decimal; allow repeated selection without page reload; never display another location's weather as selected location's weather.
- FR016–023: Persistent SQLite weather cache, valid strictly less than 15 minutes from successful retrieval; reuse fresh data, refresh expired data; isolate geographic locations; survive restart; do not cache failed or malformed responses; no stale fallback. Hits do not extend TTL.
- FR024–030: Search and weather loading states, validation feedback, controlled provider errors, retry without restart, no mismatched results during transitions or failures, no internal exception disclosure.
- FR031–032: Health endpoint independent of live provider; Open-Meteo attribution.
## Nonfunctional requirements
Responsive desktop/mobile, accessible named controls and keyboard operation; safe input/configuration/rendering/database access; bounded provider timeout; no committed secrets; maintainable implementation; focused automated frontend/backend tests; deterministic offline evaluation; reproducible build/run instructions. No personal data required.
## Exclusions
Forecasts, charts, favourites, accounts/authentication, geolocation, search history, background refresh, stale fallback, Docker Compose, extensive E2E suite and complex infrastructure. No mandatory visible timestamp. Internal architecture and visual design are delegated.
