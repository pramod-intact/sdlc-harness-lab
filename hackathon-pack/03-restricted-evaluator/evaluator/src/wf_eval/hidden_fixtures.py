"""Hidden evaluator fixtures for WeatherFlow Lite (strictly separate from dev-mock)."""

from __future__ import annotations

HIDDEN_LOCATIONS: dict[str, list[dict]] = {
    "london": [
        {
            "id": 2643743,
            "name": "London",
            "admin1": "England",
            "country": "United Kingdom",
            "latitude": 51.5085,
            "longitude": -0.1257,
        },
        {
            "id": 6058560,
            "name": "London",
            "admin1": "Ontario",
            "country": "Canada",
            "latitude": 42.9834,
            "longitude": -81.2330,
        },
    ],
    "springfield": [
        {
            "id": 4250542,
            "name": "Springfield",
            "admin1": "Illinois",
            "country": "United States",
            "latitude": 39.8017,
            "longitude": -89.6436,
        },
        {
            "id": 4409896,
            "name": "Springfield",
            "admin1": "Missouri",
            "country": "United States",
            "latitude": 37.2153,
            "longitude": -93.2982,
        },
    ],
    "münchen": [
        {
            "id": 2867714,
            "name": "München",
            "admin1": "Bavaria",
            "country": "Germany",
            "latitude": 48.1374,
            "longitude": 11.5755,
        }
    ],
    "reykjavik": [
        {
            "id": 3413829,
            "name": "Reykjavik",
            "admin1": None,
            "country": "Iceland",
            "latitude": 64.1355,
            "longitude": -21.8954,
        }
    ],
    "tokyo": [
        {
            "id": 1850147,
            "name": "Tokyo",
            "admin1": "Tokyo",
            "country": "Japan",
            "latitude": 35.6895,
            "longitude": 139.6917,
        }
    ],
    "midpoint": [
        {
            "id": 9900001,
            "name": "Midpoint",
            "admin1": "TestRegion",
            "country": "Testland",
            "latitude": 12.3456,
            "longitude": 45.6789,
        }
    ],
    "negmidpoint": [
        {
            "id": 9900002,
            "name": "NegMidpoint",
            "admin1": "TestRegion",
            "country": "Testland",
            "latitude": -12.3456,
            "longitude": -45.6789,
        }
    ],
}

# Initial hidden weather readings by normalized coordinate key "lat:lon" (4 decimals).
HIDDEN_WEATHER: dict[str, dict] = {
    # London, UK: 14.2 C -> 57.56 F -> 57.6 F
    "51.5085:-0.1257": {
        "temperature_2m": 14.2,
        "relative_humidity_2m": 76,
        "weather_code": 2,
        "wind_speed_10m": 18.4,
    },
    # London, Ontario: -12.5 C -> 9.5 F (negative temperature)
    "42.9834:-81.2330": {
        "temperature_2m": -12.5,
        "relative_humidity_2m": 82,
        "weather_code": 71,
        "wind_speed_10m": 24.1,
    },
    # Tokyo: 27.3 C -> 81.14 F -> 81.1 F
    "35.6895:139.6917": {
        "temperature_2m": 27.3,
        "relative_humidity_2m": 58,
        "weather_code": 0,
        "wind_speed_10m": 9.6,
    },
    # München: 6.4 C -> 43.52 F -> 43.5 F
    "48.1374:11.5755": {
        "temperature_2m": 6.4,
        "relative_humidity_2m": 88,
        "weather_code": 61,
        "wind_speed_10m": 13.7,
    },
    # Reykjavik: unknown WMO weather code 999, nullable region
    "64.1355:-21.8954": {
        "temperature_2m": -2.0,
        "relative_humidity_2m": 91,
        "weather_code": 999,
        "wind_speed_10m": 31.2,
    },
    # Midpoint positive: 15.25 C -> 59.45 F -> rounds midpoint away from zero to 59.5 F
    "12.3456:45.6789": {
        "temperature_2m": 15.25,
        "relative_humidity_2m": 50,
        "weather_code": 1,
        "wind_speed_10m": 10.0,
    },
    # Midpoint negative: -20.25 C -> -4.45 F -> rounds midpoint away from zero to -4.5 F
    "-12.3456:-45.6789": {
        "temperature_2m": -20.25,
        "relative_humidity_2m": 70,
        "weather_code": 75,
        "wind_speed_10m": 15.0,
    },
    # Close distinct coordinates (within 0.00003 deg — would collide under F4 rounding!)
    "51.50851:-0.12571": {
        "temperature_2m": 13.1,
        "relative_humidity_2m": 74,
        "weather_code": 2,
        "wind_speed_10m": 14.0,
    },
    "51.50854:-0.12574": {
        "temperature_2m": 16.9,
        "relative_humidity_2m": 62,
        "weather_code": 0,
        "wind_speed_10m": 8.5,
    },
}
