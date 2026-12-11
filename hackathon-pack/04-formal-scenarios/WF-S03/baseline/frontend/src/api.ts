export interface LocationItem {
  id: string;
  name: string;
  region: string | null;
  country: string;
  latitude: number;
  longitude: number;
}

export interface LocationSearchResponse {
  locations: LocationItem[];
}

export interface CurrentWeather {
  latitude: number;
  longitude: number;
  temperature: number;
  temperatureUnit: string;
  weatherCode: number;
  condition: string;
  humidity: number;
  windSpeed: number;
  windSpeedUnit: string;
}

interface ProblemDetails {
  title?: string;
  detail?: string;
  status?: number;
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '');

async function parseError(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as ProblemDetails;
    if (body.detail && typeof body.detail === 'string') {
      return body.detail;
    }
    if (body.title && typeof body.title === 'string') {
      return body.title;
    }
  } catch {
    // ignore non-JSON error body
  }
  return fallback;
}

export async function searchLocations(query: string, signal?: AbortSignal): Promise<LocationItem[]> {
  const url = `${API_BASE}/api/locations/search?query=${encodeURIComponent(query)}`;
  const res = await fetch(url, { signal });
  if (!res.ok) {
    throw new Error(await parseError(res, 'Unable to search locations. Please try again.'));
  }
  const data = (await res.json()) as LocationSearchResponse;
  return Array.isArray(data.locations) ? data.locations : [];
}

export async function getCurrentWeather(
  latitude: number,
  longitude: number,
  signal?: AbortSignal
): Promise<CurrentWeather> {
  const url = `${API_BASE}/api/weather/current?latitude=${encodeURIComponent(String(latitude))}&longitude=${encodeURIComponent(String(longitude))}`;
  const res = await fetch(url, { signal });
  if (!res.ok) {
    throw new Error(await parseError(res, 'Unable to load current weather. Please try again.'));
  }
  return (await res.json()) as CurrentWeather;
}

export function formatLocationLabel(loc: LocationItem): string {
  return loc.region ? `${loc.name}, ${loc.region}, ${loc.country}` : `${loc.name}, ${loc.country}`;
}

export function formatOneDecimal(value: number): string {
  const rounded = Math.round(value * 10) / 10;
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
}
