namespace WeatherFlow.Api.Models;

public sealed class WeatherProviderOptions
{
    public const string SectionName = "WeatherProvider";
    public string GeocodingBaseUrl { get; set; } = "https://geocoding-api.open-meteo.com";
    public string WeatherBaseUrl { get; set; } = "https://api.open-meteo.com";
    public int TimeoutSeconds { get; set; } = 5;
}

public sealed record LocationDto(
    string Id,
    string Name,
    string? Region,
    string Country,
    double Latitude,
    double Longitude);

public sealed record LocationSearchResponse(IReadOnlyList<LocationDto> Locations);

public sealed record CurrentWeatherResponse(
    double Latitude,
    double Longitude,
    double Temperature,
    string TemperatureUnit,
    int WeatherCode,
    string Condition,
    int Humidity,
    double WindSpeed,
    string WindSpeedUnit);

public sealed record HealthResponse(string Status);

public sealed class WeatherCacheEntry
{
    public string LocationKey { get; set; } = string.Empty;
    public double Latitude { get; set; }
    public double Longitude { get; set; }
    public double TemperatureC { get; set; }
    public int WeatherCode { get; set; }
    public int Humidity { get; set; }
    public double WindSpeedKmh { get; set; }
    public long RetrievedAtUtcTicks { get; set; }
}
