using System.Globalization;
using System.Text.Json;
using Microsoft.Extensions.Options;
using WeatherFlow.Api.Models;

namespace WeatherFlow.Api.Services;

public sealed class ProviderTimeoutException(string message, Exception? inner = null) : Exception(message, inner);
public sealed class ProviderFailureException(string message, Exception? inner = null) : Exception(message, inner);

public sealed record ProviderWeatherMeasurement(
    double TemperatureC,
    int WeatherCode,
    int Humidity,
    double WindSpeedKmh);

public interface IWeatherProviderClient
{
    Task<IReadOnlyList<LocationDto>> SearchLocationsAsync(string query, CancellationToken ct);
    Task<ProviderWeatherMeasurement> GetCurrentWeatherAsync(double latitude, double longitude, CancellationToken ct);
}

public sealed class OpenMeteoClient : IWeatherProviderClient
{
    private readonly HttpClient _httpClient;
    private readonly Uri _geocodingBaseUri;
    private readonly Uri _weatherBaseUri;

    public OpenMeteoClient(HttpClient httpClient, IOptions<WeatherProviderOptions> options)
    {
        _httpClient = httpClient;
        var opt = options.Value;
        _geocodingBaseUri = ValidateBaseUri(opt.GeocodingBaseUrl, "WeatherProvider:GeocodingBaseUrl");
        _weatherBaseUri = ValidateBaseUri(opt.WeatherBaseUrl, "WeatherProvider:WeatherBaseUrl");

        var timeoutSeconds = opt.TimeoutSeconds is > 0 and <= 60 ? opt.TimeoutSeconds : 5;
        _httpClient.Timeout = TimeSpan.FromSeconds(timeoutSeconds);
    }

    private static Uri ValidateBaseUri(string rawUrl, string configKey)
    {
        if (!Uri.TryCreate(rawUrl, UriKind.Absolute, out var uri) ||
            (uri.Scheme != Uri.UriSchemeHttp && uri.Scheme != Uri.UriSchemeHttps))
        {
            throw new InvalidOperationException($"Invalid provider base URL configured for {configKey}.");
        }

        var normalized = rawUrl.TrimEnd('/') + "/";
        return new Uri(normalized, UriKind.Absolute);
    }

    public async Task<IReadOnlyList<LocationDto>> SearchLocationsAsync(string query, CancellationToken ct)
    {
        var encoded = Uri.EscapeDataString(query);
        var requestUri = new Uri(_geocodingBaseUri, $"v1/search?name={encoded}&count=10&language=en&format=json");
        using var jsonDoc = await SendAndParseJsonAsync(requestUri, "geocoding", ct);

        if (jsonDoc.RootElement.ValueKind != JsonValueKind.Object)
        {
            throw new ProviderFailureException("Geocoding provider returned an unexpected payload.");
        }

        if (!jsonDoc.RootElement.TryGetProperty("results", out var resultsEl) ||
            resultsEl.ValueKind == JsonValueKind.Null)
        {
            return Array.Empty<LocationDto>();
        }

        if (resultsEl.ValueKind != JsonValueKind.Array)
        {
            throw new ProviderFailureException("Geocoding provider returned a malformed results field.");
        }

        var list = new List<LocationDto>();
        foreach (var item in resultsEl.EnumerateArray())
        {
            if (list.Count >= 10)
            {
                break;
            }

            if (item.ValueKind != JsonValueKind.Object ||
                !TryReadId(item, out var id) ||
                !TryReadRequiredString(item, "name", out var name) ||
                !TryReadRequiredString(item, "country", out var country) ||
                !TryReadFiniteDouble(item, "latitude", out var lat) ||
                !TryReadFiniteDouble(item, "longitude", out var lon))
            {
                throw new ProviderFailureException("Geocoding provider returned an incomplete location record.");
            }

            string? region = null;
            if (item.TryGetProperty("admin1", out var admin1) && admin1.ValueKind == JsonValueKind.String)
            {
                var r = admin1.GetString()?.Trim();
                region = string.IsNullOrEmpty(r) ? null : r;
            }

            list.Add(new LocationDto(id, name, region, country, lat, lon));
        }

        return list;
    }

    public async Task<ProviderWeatherMeasurement> GetCurrentWeatherAsync(
        double latitude,
        double longitude,
        CancellationToken ct)
    {
        var latStr = latitude.ToString(CultureInfo.InvariantCulture);
        var lonStr = longitude.ToString(CultureInfo.InvariantCulture);
        var requestUri = new Uri(
            _weatherBaseUri,
            $"v1/forecast?latitude={latStr}&longitude={lonStr}&current=temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m&temperature_unit=celsius&wind_speed_unit=kmh");

        using var jsonDoc = await SendAndParseJsonAsync(requestUri, "weather", ct);

        if (jsonDoc.RootElement.ValueKind != JsonValueKind.Object ||
            !jsonDoc.RootElement.TryGetProperty("current", out var currentEl) ||
            currentEl.ValueKind != JsonValueKind.Object)
        {
            throw new ProviderFailureException("Weather provider returned a malformed response.");
        }

        if (!TryReadFiniteDouble(currentEl, "temperature_2m", out var tempC) ||
            !TryReadFiniteDouble(currentEl, "relative_humidity_2m", out var humidityRaw) ||
            !TryReadFiniteDouble(currentEl, "weather_code", out var weatherCodeRaw) ||
            !TryReadFiniteDouble(currentEl, "wind_speed_10m", out var windKmh))
        {
            throw new ProviderFailureException("Weather provider response is missing required current weather fields.");
        }

        var humidity = (int)Math.Round(humidityRaw, MidpointRounding.AwayFromZero);
        var weatherCode = (int)Math.Round(weatherCodeRaw, MidpointRounding.AwayFromZero);

        return new ProviderWeatherMeasurement(tempC, weatherCode, humidity, windKmh);
    }

    private async Task<JsonDocument> SendAndParseJsonAsync(Uri uri, string providerName, CancellationToken ct)
    {
        HttpResponseMessage response;
        try
        {
            response = await _httpClient.GetAsync(uri, ct);
        }
        catch (TaskCanceledException ex) when (!ct.IsCancellationRequested)
        {
            throw new ProviderTimeoutException($"The {providerName} provider timed out.", ex);
        }
        catch (HttpRequestException ex)
        {
            throw new ProviderFailureException($"The {providerName} provider could not be reached.", ex);
        }

        using (response)
        {
            if (!response.IsSuccessStatusCode)
            {
                throw new ProviderFailureException(
                    $"The {providerName} provider returned HTTP {(int)response.StatusCode}.");
            }

            try
            {
                await using var stream = await response.Content.ReadAsStreamAsync(ct);
                return await JsonDocument.ParseAsync(stream, cancellationToken: ct);
            }
            catch (TaskCanceledException ex) when (!ct.IsCancellationRequested)
            {
                throw new ProviderTimeoutException($"Reading response from {providerName} provider timed out.", ex);
            }
            catch (JsonException ex)
            {
                throw new ProviderFailureException($"The {providerName} provider returned invalid JSON.", ex);
            }
        }
    }

    private static bool TryReadId(JsonElement obj, out string id)
    {
        id = string.Empty;
        if (!obj.TryGetProperty("id", out var el))
        {
            return false;
        }

        if (el.ValueKind == JsonValueKind.Number)
        {
            id = el.GetRawText();
            return !string.IsNullOrWhiteSpace(id);
        }

        if (el.ValueKind == JsonValueKind.String)
        {
            id = el.GetString()?.Trim() ?? string.Empty;
            return !string.IsNullOrWhiteSpace(id);
        }

        return false;
    }

    private static bool TryReadRequiredString(JsonElement obj, string prop, out string value)
    {
        value = string.Empty;
        if (!obj.TryGetProperty(prop, out var el) || el.ValueKind != JsonValueKind.String)
        {
            return false;
        }

        value = el.GetString()?.Trim() ?? string.Empty;
        return !string.IsNullOrEmpty(value);
    }

    private static bool TryReadFiniteDouble(JsonElement obj, string prop, out double value)
    {
        value = 0;
        if (!obj.TryGetProperty(prop, out var el) || el.ValueKind != JsonValueKind.Number)
        {
            return false;
        }

        if (!el.TryGetDouble(out value))
        {
            return false;
        }

        return double.IsFinite(value);
    }
}
