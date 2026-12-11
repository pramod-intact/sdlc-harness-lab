using System.Globalization;
using Microsoft.AspNetCore.Diagnostics;
using Microsoft.EntityFrameworkCore;
using WeatherFlow.Api.Data;
using WeatherFlow.Api.Models;
using WeatherFlow.Api.Services;

var builder = WebApplication.CreateBuilder(args);

builder.Services.AddOpenApi();
builder.Services.AddProblemDetails();

builder.Services.Configure<WeatherProviderOptions>(
    builder.Configuration.GetSection(WeatherProviderOptions.SectionName));

builder.Services.AddDbContext<WeatherDbContext>((sp, options) =>
{
    var config = sp.GetRequiredService<IConfiguration>();
    var connectionString = config.GetConnectionString("WeatherDb") ?? "Data Source=weatherflow.db";
    options.UseSqlite(connectionString);
});

builder.Services.AddSingleton<IAppClock, AppClock>();
builder.Services.AddScoped<WeatherCacheService>();
builder.Services.AddHttpClient<IWeatherProviderClient, OpenMeteoClient>();

var allowedOrigins = builder.Configuration.GetSection("Cors:AllowedOrigins").Get<string[]>()
    ?? ["http://localhost:5173", "http://127.0.0.1:5173"];

builder.Services.AddCors(options =>
{
    options.AddDefaultPolicy(policy =>
        policy.WithOrigins(allowedOrigins)
            .AllowAnyHeader()
            .WithMethods("GET", "OPTIONS"));
});

var app = builder.Build();

using (var scope = app.Services.CreateScope())
{
    var db = scope.ServiceProvider.GetRequiredService<WeatherDbContext>();
    db.Database.EnsureCreated();
}

app.UseExceptionHandler(exceptionApp =>
{
    exceptionApp.Run(async context =>
    {
        var feature = context.Features.Get<IExceptionHandlerFeature>();
        var ex = feature?.Error;

        var (status, title, detail) = ex switch
        {
            ProviderTimeoutException => (
                StatusCodes.Status504GatewayTimeout,
                "Weather Provider Timeout",
                "The upstream weather service timed out. Please try again."),
            ProviderFailureException => (
                StatusCodes.Status502BadGateway,
                "Weather Provider Unavailable",
                "The upstream weather service returned an invalid or failed response. Please try again."),
            _ => (
                StatusCodes.Status500InternalServerError,
                "Internal Server Error",
                "An unexpected error occurred while processing the request.")
        };

        context.Response.StatusCode = status;
        await Results.Problem(title: title, detail: detail, statusCode: status).ExecuteAsync(context);
    });
});

app.UseCors();
app.MapOpenApi();

app.MapGet("/health", () => Results.Ok(new HealthResponse("healthy")))
    .WithName("GetHealth")
    .Produces<HealthResponse>(StatusCodes.Status200OK);

app.MapGet("/api/locations/search", async (
    HttpContext httpContext,
    IWeatherProviderClient provider,
    CancellationToken ct) =>
{
    var queryValues = httpContext.Request.Query["query"];
    if (queryValues.Count != 1)
    {
        return Results.Problem(
            title: "Invalid Search Query",
            detail: "Query parameter 'query' is required and must be provided once.",
            statusCode: StatusCodes.Status400BadRequest);
    }

    var trimmed = (queryValues[0] ?? string.Empty).Trim();
    if (trimmed.Length is < 2 or > 100)
    {
        return Results.Problem(
            title: "Invalid Search Query",
            detail: "Search query must be between 2 and 100 characters after trimming.",
            statusCode: StatusCodes.Status400BadRequest);
    }

    var locations = await provider.SearchLocationsAsync(trimmed, ct);
    return Results.Ok(new LocationSearchResponse(locations));
})
.WithName("SearchLocations")
.Produces<LocationSearchResponse>(StatusCodes.Status200OK)
.ProducesProblem(StatusCodes.Status400BadRequest)
.ProducesProblem(StatusCodes.Status502BadGateway)
.ProducesProblem(StatusCodes.Status504GatewayTimeout);

app.MapGet("/api/weather/current", async (
    HttpContext httpContext,
    IWeatherProviderClient provider,
    WeatherCacheService cache,
    IAppClock clock,
    CancellationToken ct) =>
{
    var latValues = httpContext.Request.Query["latitude"];
    var lonValues = httpContext.Request.Query["longitude"];

    if (latValues.Count != 1 || lonValues.Count != 1 ||
        !TryParseFiniteCoordinate(latValues[0], -90, 90, out var latitude) ||
        !TryParseFiniteCoordinate(lonValues[0], -180, 180, out var longitude))
    {
        return Results.Problem(
            title: "Invalid Coordinates",
            detail: "Valid finite numeric 'latitude' [-90, 90] and 'longitude' [-180, 180] are required.",
            statusCode: StatusCodes.Status400BadRequest);
    }

    var locationKey = WeatherCacheService.BuildLocationKey(latitude, longitude);
    var nowUtc = clock.UtcNow;

    var cached = await cache.GetFreshAsync(locationKey, nowUtc, ct);
    ProviderWeatherMeasurement measurement;

    if (cached is not null)
    {
        measurement = new ProviderWeatherMeasurement(
            cached.TemperatureC,
            cached.WeatherCode,
            cached.Humidity,
            cached.WindSpeedKmh);
    }
    else
    {
        measurement = await provider.GetCurrentWeatherAsync(latitude, longitude, ct);
        await cache.SaveAsync(locationKey, latitude, longitude, measurement, clock.UtcNow, ct);
    }

    var response = new CurrentWeatherResponse(
        Latitude: latitude,
        Longitude: longitude,
        Temperature: Math.Round(measurement.TemperatureC, 1, MidpointRounding.AwayFromZero),
        TemperatureUnit: "C",
        WeatherCode: measurement.WeatherCode,
        Condition: WeatherCodeMapper.ToCondition(measurement.WeatherCode),
        Humidity: measurement.Humidity,
        WindSpeed: Math.Round(measurement.WindSpeedKmh, 1, MidpointRounding.AwayFromZero),
        WindSpeedUnit: "km/h");

    return Results.Ok(response);
})
.WithName("GetCurrentWeather")
.Produces<CurrentWeatherResponse>(StatusCodes.Status200OK)
.ProducesProblem(StatusCodes.Status400BadRequest)
.ProducesProblem(StatusCodes.Status502BadGateway)
.ProducesProblem(StatusCodes.Status504GatewayTimeout);

app.Run();

static bool TryParseFiniteCoordinate(string? raw, double min, double max, out double value)
{
    value = 0;
    if (string.IsNullOrWhiteSpace(raw))
    {
        return false;
    }

    var trimmed = raw.Trim();
    if (!double.TryParse(trimmed, NumberStyles.Float, CultureInfo.InvariantCulture, out value))
    {
        return false;
    }

    return double.IsFinite(value) && value >= min && value <= max;
}

public partial class Program;
