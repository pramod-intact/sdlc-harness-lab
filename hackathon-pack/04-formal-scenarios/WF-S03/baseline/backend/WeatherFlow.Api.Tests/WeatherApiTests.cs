using System.Net;
using System.Net.Http.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using WeatherFlow.Api.Models;
using WeatherFlow.Api.Services;
using Xunit;

namespace WeatherFlow.Api.Tests;

public sealed class WeatherApiTests : IDisposable
{
    private readonly string _tempDir;

    public WeatherApiTests()
    {
        _tempDir = Path.Combine(Path.GetTempPath(), $"wf-tests-{Guid.NewGuid():N}");
        Directory.CreateDirectory(_tempDir);
    }

    public void Dispose()
    {
        try { Directory.Delete(_tempDir, recursive: true); } catch { /* ignore cleanup lock */ }
    }

    private sealed class FakeProvider : IWeatherProviderClient
    {
        public int SearchCalls { get; private set; }
        public int WeatherCalls { get; private set; }
        public Func<string, IReadOnlyList<LocationDto>>? OnSearch { get; set; }
        public Func<double, double, ProviderWeatherMeasurement>? OnWeather { get; set; }

        public Task<IReadOnlyList<LocationDto>> SearchLocationsAsync(string query, CancellationToken ct)
        {
            SearchCalls++;
            if (OnSearch is not null)
            {
                return Task.FromResult(OnSearch(query));
            }
            return Task.FromResult<IReadOnlyList<LocationDto>>(
            [
                new LocationDto("2643743", "London", "England", "United Kingdom", 51.5085, -0.1257)
            ]);
        }

        public Task<ProviderWeatherMeasurement> GetCurrentWeatherAsync(double latitude, double longitude, CancellationToken ct)
        {
            WeatherCalls++;
            if (OnWeather is not null)
            {
                return Task.FromResult(OnWeather(latitude, longitude));
            }
            return Task.FromResult(new ProviderWeatherMeasurement(14.2, 2, 76, 18.4));
        }
    }

    private WebApplicationFactory<Program> CreateFactory(
        string dbPath,
        string clockFilePath,
        FakeProvider provider,
        string environment = "Testing")
    {
        return new WebApplicationFactory<Program>().WithWebHostBuilder(builder =>
        {
            builder.UseEnvironment(environment);
            builder.ConfigureAppConfiguration((_, config) =>
            {
                config.AddInMemoryCollection(new Dictionary<string, string?>
                {
                    ["ConnectionStrings:WeatherDb"] = $"Data Source={dbPath}",
                    ["Evaluation:ClockFile"] = clockFilePath
                });
            });
            builder.ConfigureServices(services =>
            {
                services.RemoveAll<IWeatherProviderClient>();
                services.AddSingleton<IWeatherProviderClient>(provider);
            });
        });
    }

    [Fact]
    public async Task HealthEndpointReturnsHealthy()
    {
        var provider = new FakeProvider();
        using var factory = CreateFactory(Path.Combine(_tempDir, "h.db"), Path.Combine(_tempDir, "c.txt"), provider);
        var client = factory.CreateClient();

        var res = await client.GetAsync("/health");
        Assert.Equal(HttpStatusCode.OK, res.StatusCode);
        var payload = await res.Content.ReadFromJsonAsync<HealthResponse>();
        Assert.Equal("healthy", payload?.Status);
    }

    [Theory]
    [InlineData("")]
    [InlineData("a")]
    [InlineData("   a   ")]
    public async Task LocationSearchRejectsInvalidLength(string query)
    {
        var provider = new FakeProvider();
        using var factory = CreateFactory(Path.Combine(_tempDir, "s.db"), Path.Combine(_tempDir, "c.txt"), provider);
        var client = factory.CreateClient();

        var res = await client.GetAsync($"/api/locations/search?query={Uri.EscapeDataString(query)}");
        Assert.Equal(HttpStatusCode.BadRequest, res.StatusCode);
        Assert.Equal(0, provider.SearchCalls);
    }

    [Fact]
    public async Task WeatherEndpointValidatesCoordinates()
    {
        var provider = new FakeProvider();
        using var factory = CreateFactory(Path.Combine(_tempDir, "v.db"), Path.Combine(_tempDir, "c.txt"), provider);
        var client = factory.CreateClient();

        var r1 = await client.GetAsync("/api/weather/current?latitude=91&longitude=0");
        var r2 = await client.GetAsync("/api/weather/current?latitude=51.5&longitude=abc");
        var r3 = await client.GetAsync("/api/weather/current?latitude=NaN&longitude=0");

        Assert.Equal(HttpStatusCode.BadRequest, r1.StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, r2.StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, r3.StatusCode);
        Assert.Equal(0, provider.WeatherCalls);
    }

    [Fact]
    public async Task CacheReusesWithin15MinutesWithoutSlidingAndRefreshesAt15Minutes()
    {
        var dbPath = Path.Combine(_tempDir, "cache.db");
        var clockPath = Path.Combine(_tempDir, "clock.txt");
        File.WriteAllText(clockPath, "2026-12-10T10:00:00Z");

        var provider = new FakeProvider
        {
            OnWeather = (_, _) => new ProviderWeatherMeasurement(14.2, 2, 76, 18.4)
        };

        using var factory = CreateFactory(dbPath, clockPath, provider);
        var client = factory.CreateClient();

        // First call at 10:00:00 -> provider hit #1
        var first = await client.GetFromJsonAsync<CurrentWeatherResponse>(
            "/api/weather/current?latitude=51.5085&longitude=-0.1257");
        Assert.Equal(14.2, first?.Temperature);
        Assert.Equal("Partly cloudy", first?.Condition);
        Assert.Equal(1, provider.WeatherCalls);

        // At 10:14:59 -> cache hit, no provider call, does not extend expiry
        File.WriteAllText(clockPath, "2026-12-10T10:14:59Z");
        var second = await client.GetFromJsonAsync<CurrentWeatherResponse>(
            "/api/weather/current?latitude=51.5085&longitude=-0.1257");
        Assert.Equal(14.2, second?.Temperature);
        Assert.Equal(1, provider.WeatherCalls);

        // At 10:15:00 -> expired -> provider hit #2
        File.WriteAllText(clockPath, "2026-12-10T10:15:00Z");
        provider.OnWeather = (_, _) => new ProviderWeatherMeasurement(16.8, 0, 65, 10.5);
        var third = await client.GetFromJsonAsync<CurrentWeatherResponse>(
            "/api/weather/current?latitude=51.5085&longitude=-0.1257");
        Assert.Equal(16.8, third?.Temperature);
        Assert.Equal("Clear sky", third?.Condition);
        Assert.Equal(2, provider.WeatherCalls);
    }

    [Fact]
    public async Task CacheIsolatesDistinctLocations()
    {
        var dbPath = Path.Combine(_tempDir, "iso.db");
        var clockPath = Path.Combine(_tempDir, "clock.txt");
        File.WriteAllText(clockPath, "2026-12-10T10:00:00Z");

        var provider = new FakeProvider
        {
            OnWeather = (lat, _) => lat > 50
                ? new ProviderWeatherMeasurement(10.0, 3, 80, 15.0)
                : new ProviderWeatherMeasurement(25.5, 0, 45, 7.2)
        };

        using var factory = CreateFactory(dbPath, clockPath, provider);
        var client = factory.CreateClient();

        var london = await client.GetFromJsonAsync<CurrentWeatherResponse>(
            "/api/weather/current?latitude=51.5085&longitude=-0.1257");
        var tokyo = await client.GetFromJsonAsync<CurrentWeatherResponse>(
            "/api/weather/current?latitude=35.6762&longitude=139.6503");

        Assert.Equal(10.0, london?.Temperature);
        Assert.Equal(25.5, tokyo?.Temperature);
        Assert.Equal(2, provider.WeatherCalls);
    }

    [Fact]
    public async Task CacheIsolatesCloseDistinctCoordinatesWithoutRoundingCollision()
    {
        var dbPath = Path.Combine(_tempDir, "close-iso.db");
        var clockPath = Path.Combine(_tempDir, "clock.txt");
        File.WriteAllText(clockPath, "2026-12-10T10:00:00Z");

        var provider = new FakeProvider
        {
            OnWeather = (lat, _) => lat < 51.50852
                ? new ProviderWeatherMeasurement(11.1, 1, 70, 10.0)
                : new ProviderWeatherMeasurement(19.9, 0, 50, 5.0)
        };

        using var factory = CreateFactory(dbPath, clockPath, provider);
        var client = factory.CreateClient();

        var p1 = await client.GetFromJsonAsync<CurrentWeatherResponse>(
            "/api/weather/current?latitude=51.50851&longitude=-0.12571");
        var p2 = await client.GetFromJsonAsync<CurrentWeatherResponse>(
            "/api/weather/current?latitude=51.50854&longitude=-0.12574");
        // Equivalent numeric formatting (51.508510) still hits p1's cache
        var p1Repeat = await client.GetFromJsonAsync<CurrentWeatherResponse>(
            "/api/weather/current?latitude=51.508510&longitude=-0.125710");

        Assert.Equal(11.1, p1?.Temperature);
        Assert.Equal(19.9, p2?.Temperature);
        Assert.Equal(11.1, p1Repeat?.Temperature);
        Assert.Equal(2, provider.WeatherCalls);
    }

    [Fact]
    public async Task CachePersistsAcrossRestart()
    {
        var dbPath = Path.Combine(_tempDir, "restart.db");
        var clockPath = Path.Combine(_tempDir, "clock.txt");
        File.WriteAllText(clockPath, "2026-12-10T10:00:00Z");

        var p1 = new FakeProvider();
        using (var f1 = CreateFactory(dbPath, clockPath, p1))
        {
            var c1 = f1.CreateClient();
            await c1.GetFromJsonAsync<CurrentWeatherResponse>(
                "/api/weather/current?latitude=51.5085&longitude=-0.1257");
            Assert.Equal(1, p1.WeatherCalls);
        }

        // Restart host 5 minutes later; should hit persisted SQLite cache
        File.WriteAllText(clockPath, "2026-12-10T10:05:00Z");
        var p2 = new FakeProvider();
        using (var f2 = CreateFactory(dbPath, clockPath, p2))
        {
            var c2 = f2.CreateClient();
            var res = await c2.GetFromJsonAsync<CurrentWeatherResponse>(
                "/api/weather/current?latitude=51.5085&longitude=-0.1257");
            Assert.Equal(14.2, res?.Temperature);
            Assert.Equal(0, p2.WeatherCalls);
        }
    }

    [Fact]
    public async Task ProviderFailuresReturnControlledProblemDetailsWithoutStaleFallback()
    {
        var dbPath = Path.Combine(_tempDir, "fail.db");
        var clockPath = Path.Combine(_tempDir, "clock.txt");
        File.WriteAllText(clockPath, "2026-12-10T10:00:00Z");

        var provider = new FakeProvider();
        using var factory = CreateFactory(dbPath, clockPath, provider);
        var client = factory.CreateClient();

        // Populate cache
        await client.GetFromJsonAsync<CurrentWeatherResponse>(
            "/api/weather/current?latitude=51.5085&longitude=-0.1257");

        // Advance past expiry and fail provider
        File.WriteAllText(clockPath, "2026-12-10T10:20:00Z");
        provider.OnWeather = (_, _) => throw new ProviderFailureException("secret-upstream-stacktrace");

        var errRes = await client.GetAsync("/api/weather/current?latitude=51.5085&longitude=-0.1257");
        Assert.Equal(HttpStatusCode.BadGateway, errRes.StatusCode);
        var body = await errRes.Content.ReadAsStringAsync();
        Assert.DoesNotContain("secret-upstream-stacktrace", body);

        provider.OnWeather = (_, _) => throw new ProviderTimeoutException("timeout");
        var timeoutRes = await client.GetAsync("/api/weather/current?latitude=51.5085&longitude=-0.1257");
        Assert.Equal(HttpStatusCode.GatewayTimeout, timeoutRes.StatusCode);
    }

    [Fact]
    public void UnknownWeatherCodeFallsBackToUnknown()
    {
        Assert.Equal("Unknown", WeatherCodeMapper.ToCondition(999));
        Assert.Equal("Clear sky", WeatherCodeMapper.ToCondition(0));
    }

    [Fact]
    public void ProductionEnvironmentIgnoresEvaluationClockFile()
    {
        var clockPath = Path.Combine(_tempDir, "prod-clock.txt");
        File.WriteAllText(clockPath, "2000-01-01T00:00:00Z");
        var provider = new FakeProvider();
        using var factory = CreateFactory(Path.Combine(_tempDir, "prod.db"), clockPath, provider, environment: "Production");
        var clock = factory.Services.GetRequiredService<IAppClock>();
        Assert.True(clock.UtcNow.Year >= 2025);
    }
}
