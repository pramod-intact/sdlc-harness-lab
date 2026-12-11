"""Deterministic hidden Open-Meteo mock HTTP server for independent evaluation."""

from __future__ import annotations

import copy
import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from wf_eval.hidden_fixtures import HIDDEN_LOCATIONS, HIDDEN_WEATHER


@dataclass
class MockRequestLog:
    endpoint: str
    path: str
    query: dict[str, list[str]]
    status: int
    timestamp: float


@dataclass
class MockControlState:
    geocoding_mode: str = "ok"  # ok | error_500 | malformed | timeout
    weather_mode: str = "ok"  # ok | error_500 | malformed | timeout
    timeout_delay_seconds: float = 3.0
    weather_delay_by_key: dict[str, float] = field(default_factory=dict)
    weather_overrides: dict[str, dict] = field(default_factory=dict)
    requests: list[MockRequestLog] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def reset(self) -> None:
        with self.lock:
            self.geocoding_mode = "ok"
            self.weather_mode = "ok"
            self.weather_delay_by_key.clear()
            self.weather_overrides.clear()
            self.requests.clear()

    def count(self, endpoint: str) -> int:
        with self.lock:
            return sum(1 for r in self.requests if r.endpoint == endpoint)


class HiddenOpenMeteoMock:
    """In-process deterministic Open-Meteo mock bound to an ephemeral loopback port."""

    def __init__(self) -> None:
        self.state = MockControlState()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        state = self.state

        class Handler(BaseHTTPRequestHandler):
            def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                qs = parse_qs(parsed.query)

                if parsed.path == "/v1/search":
                    with state.lock:
                        mode = state.geocoding_mode
                        delay = state.timeout_delay_seconds
                    if mode == "timeout":
                        time.sleep(delay)
                    if mode == "error_500":
                        status = 500
                        body = b'{"error": true, "reason": "mock geocoding failure"}'
                    elif mode == "malformed":
                        status = 200
                        body = b"{not-valid-json"
                    else:
                        status = 200
                        name = (qs.get("name", [""])[0] or "").strip().lower()
                        results = copy.deepcopy(HIDDEN_LOCATIONS.get(name, []))
                        body = json.dumps({"results": results}).encode("utf-8")
                    with state.lock:
                        state.requests.append(MockRequestLog("geocoding", parsed.path, qs, status, time.time()))
                    self._send(status, body)
                    return

                if parsed.path == "/v1/forecast":
                    try:
                        lat = float(qs["latitude"][0])
                        lon = float(qs["longitude"][0])
                        exact_key = f"{lat}:{lon}"
                        f4_key = f"{lat:.4f}:{lon:.4f}"
                        key = exact_key if exact_key in HIDDEN_WEATHER else f4_key
                    except (KeyError, ValueError):
                        self._send(400, b'{"error": true, "reason": "bad coords"}')
                        return

                    with state.lock:
                        mode = state.weather_mode
                        delay = state.timeout_delay_seconds
                        key_delay = state.weather_delay_by_key.get(key, 0.0)
                        override = copy.deepcopy(state.weather_overrides.get(key))

                    if mode == "timeout":
                        time.sleep(delay)
                    elif key_delay > 0:
                        time.sleep(key_delay)

                    if mode == "error_500":
                        status = 500
                        body = b'{"error": true, "reason": "mock weather failure"}'
                    elif mode == "malformed":
                        status = 200
                        body = b'{"current": {"temperature_2m": "oops"}}'
                    else:
                        status = 200
                        current = override or copy.deepcopy(
                            HIDDEN_WEATHER.get(
                                key,
                                {
                                    "temperature_2m": 11.1,
                                    "relative_humidity_2m": 55,
                                    "weather_code": 3,
                                    "wind_speed_10m": 12.0,
                                },
                            )
                        )
                        body = json.dumps({"latitude": lat, "longitude": lon, "current": current}).encode("utf-8")

                    with state.lock:
                        state.requests.append(MockRequestLog("weather", parsed.path, qs, status, time.time()))
                    self._send(status, body)
                    return

                self._send(404, b'{"error": true}')

            def log_message(self, format: str, *args) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None
