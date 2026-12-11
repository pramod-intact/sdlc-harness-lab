import { FormEvent, useRef, useState } from 'react';
import {
  CurrentWeather,
  LocationItem,
  formatLocationLabel,
  formatOneDecimal,
  getCurrentWeather,
  searchLocations
} from './api';

export default function App() {
  const [query, setQuery] = useState('');
  const [locations, setLocations] = useState<LocationItem[]>([]);
  const [hasSearched, setHasSearched] = useState(false);
  const [searchLoading, setSearchLoading] = useState(false);

  const [selectedLocation, setSelectedLocation] = useState<LocationItem | null>(null);
  const [weather, setWeather] = useState<CurrentWeather | null>(null);
  const [weatherLoading, setWeatherLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const searchRequestId = useRef(0);
  const weatherRequestId = useRef(0);

  async function handleSearchSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const trimmed = query.trim();
    if (trimmed.length < 2 || trimmed.length > 100) {
      setErrorMessage('Please enter a city name between 2 and 100 characters.');
      setLocations([]);
      setHasSearched(false);
      return;
    }

    const reqId = ++searchRequestId.current;
    setErrorMessage(null);
    setSearchLoading(true);
    setHasSearched(false);

    try {
      const results = await searchLocations(trimmed);
      if (reqId !== searchRequestId.current) return;
      setLocations(results);
      setHasSearched(true);
    } catch (err) {
      if (reqId !== searchRequestId.current) return;
      setLocations([]);
      setHasSearched(false);
      setErrorMessage(err instanceof Error ? err.message : 'Unable to search locations.');
    } finally {
      if (reqId === searchRequestId.current) {
        setSearchLoading(false);
      }
    }
  }

  async function handleSelectLocation(loc: LocationItem) {
    const reqId = ++weatherRequestId.current;
    setSelectedLocation(loc);
    setWeather(null);
    setErrorMessage(null);
    setWeatherLoading(true);

    try {
      const data = await getCurrentWeather(loc.latitude, loc.longitude);
      if (reqId !== weatherRequestId.current) return;
      setWeather(data);
    } catch (err) {
      if (reqId !== weatherRequestId.current) return;
      setWeather(null);
      setErrorMessage(err instanceof Error ? err.message : 'Unable to load current weather.');
    } finally {
      if (reqId === weatherRequestId.current) {
        setWeatherLoading(false);
      }
    }
  }

  return (
    <div className="page">
      <header className="header">
        <h1>WeatherFlow Lite</h1>
        <p className="subtitle">Current weather search</p>
      </header>

      <main className="main">
        <section className="card" aria-label="City search">
          <form className="search-form" onSubmit={handleSearchSubmit} noValidate>
            <label htmlFor="city-search-input" className="sr-only">
              City name
            </label>
            <input
              id="city-search-input"
              data-testid="city-search-input"
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search for a city (e.g. London)"
              aria-label="Search for a city"
              autoComplete="off"
            />
            <button
              type="submit"
              data-testid="city-search-submit"
              disabled={searchLoading}
            >
              Search
            </button>
          </form>

          {searchLoading && (
            <p className="status" role="status" data-testid="search-loading">
              Searching locations...
            </p>
          )}

          {errorMessage && (
            <div className="error" role="alert" data-testid="error-message">
              {errorMessage}
            </div>
          )}

          {!searchLoading && hasSearched && locations.length === 0 && (
            <p className="status" data-testid="no-results">
              No matching locations found.
            </p>
          )}

          {locations.length > 0 && (
            <ul className="results-list" data-testid="location-results" aria-label="Matching locations">
              {locations.map((loc) => {
                const isSelected = selectedLocation?.id === loc.id;
                return (
                  <li key={`${loc.id}-${loc.latitude}-${loc.longitude}`}>
                    <button
                      type="button"
                      className={`result-item${isSelected ? ' selected' : ''}`}
                      data-testid="location-result"
                      aria-pressed={isSelected}
                      onClick={() => handleSelectLocation(loc)}
                    >
                      <span className="result-name">{formatLocationLabel(loc)}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section className="card" aria-label="Current weather">
          {selectedLocation ? (
            <>
              <h2 className="selected-heading" data-testid="selected-location">
                {formatLocationLabel(selectedLocation)}
              </h2>

              {weatherLoading && (
                <p className="status" role="status" data-testid="weather-loading">
                  Loading current weather...
                </p>
              )}

              {!weatherLoading && weather && (
                <div className="weather-grid">
                  <div className="metric">
                    <span className="metric-label">Temperature</span>
                    <span className="metric-value" data-testid="weather-temperature">
                      {formatOneDecimal(weather.temperature)} °{weather.temperatureUnit}
                    </span>
                  </div>
                  <div className="metric">
                    <span className="metric-label">Condition</span>
                    <span className="metric-value" data-testid="weather-condition">
                      {weather.condition}
                    </span>
                  </div>
                  <div className="metric">
                    <span className="metric-label">Humidity</span>
                    <span className="metric-value" data-testid="weather-humidity">
                      {weather.humidity}%
                    </span>
                  </div>
                  <div className="metric">
                    <span className="metric-label">Wind Speed</span>
                    <span className="metric-value" data-testid="weather-wind-speed">
                      {formatOneDecimal(weather.windSpeed)} {weather.windSpeedUnit}
                    </span>
                  </div>
                </div>
              )}
            </>
          ) : (
            <p className="placeholder">Search and select a city to view current weather.</p>
          )}
        </section>
      </main>

      <footer className="footer">
        <p>Weather data by Open-Meteo.com</p>
      </footer>
    </div>
  );
}
