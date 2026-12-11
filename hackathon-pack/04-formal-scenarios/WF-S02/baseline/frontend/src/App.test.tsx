import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from './App';

describe('WeatherFlow Lite App', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('validates short queries without calling backend', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    render(<App />);

    fireEvent.change(screen.getByTestId('city-search-input'), { target: { value: 'a' } });
    fireEvent.click(screen.getByTestId('city-search-submit'));

    expect(screen.getByTestId('error-message')).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('searches locations and displays selected location weather', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            locations: [
              {
                id: '2643743',
                name: 'London',
                region: 'England',
                country: 'United Kingdom',
                latitude: 51.5085,
                longitude: -0.1257
              },
              {
                id: '6058560',
                name: 'London',
                region: 'Ontario',
                country: 'Canada',
                latitude: 42.9834,
                longitude: -81.233
              }
            ]
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            latitude: 51.5085,
            longitude: -0.1257,
            temperature: 14.2,
            temperatureUnit: 'C',
            weatherCode: 2,
            condition: 'Partly cloudy',
            humidity: 76,
            windSpeed: 18.4,
            windSpeedUnit: 'km/h'
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      );

    render(<App />);
    fireEvent.change(screen.getByTestId('city-search-input'), { target: { value: 'London' } });
    fireEvent.click(screen.getByTestId('city-search-submit'));

    const items = await screen.findAllByTestId('location-result');
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('London, England, United Kingdom');
    expect(items[1]).toHaveTextContent('London, Ontario, Canada');

    fireEvent.click(items[0]);

    await waitFor(() => {
      expect(screen.getByTestId('selected-location')).toHaveTextContent('London, England, United Kingdom');
      expect(screen.getByTestId('weather-temperature')).toHaveTextContent('14.2 °C');
      expect(screen.getByTestId('weather-condition')).toHaveTextContent('Partly cloudy');
      expect(screen.getByTestId('weather-humidity')).toHaveTextContent('76%');
      expect(screen.getByTestId('weather-wind-speed')).toHaveTextContent('18.4 km/h');
    });
  });

  it('shows no results message when search returns empty list', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ locations: [] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' }
      })
    );

    render(<App />);
    fireEvent.change(screen.getByTestId('city-search-input'), { target: { value: 'NowhereCity' } });
    fireEvent.click(screen.getByTestId('city-search-submit'));

    expect(await screen.findByTestId('no-results')).toBeInTheDocument();
  });

  it('clears previous weather on provider error to avoid mismatched results', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            locations: [
              { id: '1', name: 'Paris', region: 'Ile-de-France', country: 'France', latitude: 48.8566, longitude: 2.3522 },
              { id: '2', name: 'Rome', region: 'Lazio', country: 'Italy', latitude: 41.9028, longitude: 12.4964 }
            ]
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            latitude: 48.8566,
            longitude: 2.3522,
            temperature: 20.0,
            temperatureUnit: 'C',
            weatherCode: 0,
            condition: 'Clear sky',
            humidity: 50,
            windSpeed: 10.0,
            windSpeedUnit: 'km/h'
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ title: 'Weather Provider Unavailable', status: 502, detail: 'Upstream failed.' }),
          { status: 502, headers: { 'Content-Type': 'application/problem+json' } }
        )
      );

    render(<App />);
    fireEvent.change(screen.getByTestId('city-search-input'), { target: { value: 'Europe' } });
    fireEvent.click(screen.getByTestId('city-search-submit'));

    const items = await screen.findAllByTestId('location-result');
    fireEvent.click(items[0]);
    expect(await screen.findByTestId('weather-temperature')).toHaveTextContent('20 °C');

    fireEvent.click(items[1]);
    expect(await screen.findByTestId('error-message')).toHaveTextContent('Upstream failed.');
    expect(screen.queryByTestId('weather-temperature')).not.toBeInTheDocument();
  });
});
