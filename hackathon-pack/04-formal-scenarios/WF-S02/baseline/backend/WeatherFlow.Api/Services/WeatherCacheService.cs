using System.Globalization;
using Microsoft.EntityFrameworkCore;
using WeatherFlow.Api.Data;
using WeatherFlow.Api.Models;

namespace WeatherFlow.Api.Services;

public sealed class WeatherCacheService(WeatherDbContext db)
{
    public static readonly TimeSpan CacheTtl = TimeSpan.FromMinutes(15);

    public static string BuildLocationKey(double latitude, double longitude)
    {
        var normLat = latitude == 0 ? 0.0 : latitude;
        var normLon = longitude == 0 ? 0.0 : longitude;
        var lat = normLat.ToString("G17", CultureInfo.InvariantCulture);
        var lon = normLon.ToString("G17", CultureInfo.InvariantCulture);
        return $"{lat}:{lon}";
    }

    public async Task<WeatherCacheEntry?> GetFreshAsync(
        string locationKey,
        DateTimeOffset nowUtc,
        CancellationToken ct)
    {
        var cutoffTicks = (nowUtc - CacheTtl).UtcTicks;
        return await db.WeatherCacheEntries
            .AsNoTracking()
            .Where(e => e.LocationKey == locationKey && e.RetrievedAtUtcTicks > cutoffTicks)
            .OrderByDescending(e => e.RetrievedAtUtcTicks)
            .FirstOrDefaultAsync(ct);
    }

    public async Task SaveAsync(
        string locationKey,
        double latitude,
        double longitude,
        ProviderWeatherMeasurement measurement,
        DateTimeOffset retrievedAtUtc,
        CancellationToken ct)
    {
        var existing = await db.WeatherCacheEntries
            .FirstOrDefaultAsync(e => e.LocationKey == locationKey, ct);

        if (existing is null)
        {
            db.WeatherCacheEntries.Add(new WeatherCacheEntry
            {
                LocationKey = locationKey,
                Latitude = latitude,
                Longitude = longitude,
                TemperatureC = measurement.TemperatureC,
                WeatherCode = measurement.WeatherCode,
                Humidity = measurement.Humidity,
                WindSpeedKmh = measurement.WindSpeedKmh,
                RetrievedAtUtcTicks = retrievedAtUtc.UtcTicks
            });
        }
        else
        {
            existing.Latitude = latitude;
            existing.Longitude = longitude;
            existing.TemperatureC = measurement.TemperatureC;
            existing.WeatherCode = measurement.WeatherCode;
            existing.Humidity = measurement.Humidity;
            existing.WindSpeedKmh = measurement.WindSpeedKmh;
            existing.RetrievedAtUtcTicks = retrievedAtUtc.UtcTicks;
        }

        await db.SaveChangesAsync(ct);
    }
}
