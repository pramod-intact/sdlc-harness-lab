using System.Globalization;

namespace WeatherFlow.Api.Services;

public interface IAppClock
{
    DateTimeOffset UtcNow { get; }
}

public sealed class AppClock : IAppClock
{
    private readonly string? _clockFilePath;
    private readonly bool _isTesting;

    public AppClock(IConfiguration configuration, IHostEnvironment environment)
    {
        _isTesting = string.Equals(environment.EnvironmentName, "Testing", StringComparison.OrdinalIgnoreCase);
        _clockFilePath = _isTesting ? configuration["Evaluation:ClockFile"] : null;
    }

    public DateTimeOffset UtcNow
    {
        get
        {
            if (!_isTesting || string.IsNullOrWhiteSpace(_clockFilePath) || !File.Exists(_clockFilePath))
            {
                return DateTimeOffset.UtcNow;
            }

            var raw = File.ReadAllText(_clockFilePath).Trim();
            if (DateTimeOffset.TryParse(
                    raw,
                    CultureInfo.InvariantCulture,
                    DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal,
                    out var parsed))
            {
                return parsed;
            }

            throw new InvalidOperationException("Configured evaluation clock file does not contain a valid UTC timestamp.");
        }
    }
}

public static class WeatherCodeMapper
{
    public static string ToCondition(int weatherCode) => weatherCode switch
    {
        0 => "Clear sky",
        1 => "Mainly clear",
        2 => "Partly cloudy",
        3 => "Overcast",
        45 or 48 => "Fog",
        51 or 53 or 55 => "Drizzle",
        56 or 57 => "Freezing drizzle",
        61 or 63 or 65 => "Rain",
        66 or 67 => "Freezing rain",
        71 or 73 or 75 => "Snow fall",
        77 => "Snow grains",
        80 or 81 or 82 => "Rain showers",
        85 or 86 => "Snow showers",
        95 => "Thunderstorm",
        96 or 99 => "Thunderstorm with hail",
        _ => "Unknown"
    };
}
