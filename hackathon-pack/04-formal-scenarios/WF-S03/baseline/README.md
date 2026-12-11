# WeatherFlow Lite

WeatherFlow Lite is a responsive single-page current-weather application built with React 19 + TypeScript + Vite and a .NET 10 ASP.NET Core REST backend with EF Core SQLite caching.

## Prerequisites
- .NET SDK `10.0.100`
- Node.js `22.14.0` and npm

## Setup, Build, Test, Run
```bash
bash scripts/setup.sh
bash scripts/build.sh
bash scripts/test.sh
bash scripts/run.sh
```
Default ports: frontend `5173`, backend `5080` (configurable via `FRONTEND_PORT`, `BACKEND_PORT`, `VITE_API_PROXY_TARGET`).

## Configuration
- `WeatherProvider__GeocodingBaseUrl` (default: `https://geocoding-api.open-meteo.com`)
- `WeatherProvider__WeatherBaseUrl` (default: `https://api.open-meteo.com`)
- `WeatherProvider__TimeoutSeconds` (default: `5`)
- `ConnectionStrings__WeatherDb` (default: `Data Source=weatherflow.db`)
- `Evaluation__ClockFile` (read **only** when `ASPNETCORE_ENVIRONMENT=Testing`; ignored in Production)

## API Endpoints
- `GET /health` -> `{"status":"healthy"}` (HTTP 200 independent of upstream provider)
- `GET /api/locations/search?query=London` -> `{"locations":[...]}` (2–100 trimmed characters, up to 10 results)
- `GET /api/weather/current?latitude=51.5085&longitude=-0.1257` -> current weather in Celsius (`km/h` wind, `%` humidity)
- OpenAPI specification served at `/openapi/v1.json`

## Caching
- File-backed SQLite via EF Core (`WeatherCacheEntries`), keyed by normalized geographic coordinates (`lat:lon`).
- Valid strictly less than 15 minutes from successful retrieval (non-sliding TTL).
- Persists across restarts; failed or malformed provider responses are never cached; no stale fallback.

## Attribution & Limitations
- Weather data by Open-Meteo.com (CC BY 4.0 non-commercial free tier; commercial usage requires an Open-Meteo commercial plan).
- Scope intentionally excludes forecasts, charts, favourites, authentication, geolocation, search history, and stale fallback.
