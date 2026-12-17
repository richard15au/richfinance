"""Unit tests for the monthly audit Lambda. Run with ``pytest lambdas/monthly_audit``."""

import json
import sys
from datetime import date
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parent))

import handler  # noqa: E402


class Recorder:
    """Stands in for ``handler.post_json``; records calls and answers like the API."""

    def __init__(self, alert_count: int = 2) -> None:
        self.calls: list[tuple[str, dict | None]] = []
        self.alert_count = alert_count

    def __call__(self, url: str, payload: dict | None = None):
        self.calls.append((url, payload))
        return [{"id": index} for index in range(self.alert_count)]


def test_lambda_handler_scans_and_archives_the_current_month(monkeypatch):
    recorder = Recorder(alert_count=3)
    monkeypatch.setattr(handler, "post_json", recorder)
    monkeypatch.setenv("RICHFINANCE_API_URL", "http://api.test:8000/")

    result = handler.lambda_handler({}, None)

    month = date.today().strftime("%Y-%m")
    assert recorder.calls == [
        ("http://api.test:8000/api/alerts/scan", None),
        ("http://api.test:8000/api/reports/generate-monthly", {"month": month}),
    ]
    assert result == {
        "statusCode": 200,
        "alerts_scanned": 3,
        "report_month": month,
        "ok": True,
    }


def test_lambda_handler_defaults_to_host_docker_internal(monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(handler, "post_json", recorder)
    monkeypatch.delenv("RICHFINANCE_API_URL", raising=False)

    handler.lambda_handler({}, None)

    assert recorder.calls[0][0] == "http://host.docker.internal:8000/api/alerts/scan"


def test_lambda_handler_reports_failure_when_the_api_is_unreachable(monkeypatch):
    def unreachable(url: str, payload: dict | None = None):
        raise URLError("connection refused")

    monkeypatch.setattr(handler, "post_json", unreachable)

    result = handler.lambda_handler({}, None)

    assert result["ok"] is False
    assert result["statusCode"] == 502
    assert result["alerts_scanned"] == 0
    assert result["report_month"] == date.today().strftime("%Y-%m")


def test_lambda_handler_keeps_the_alert_count_when_only_the_report_fails(monkeypatch):
    def report_fails(url: str, payload: dict | None = None):
        if url.endswith("/api/reports/generate-monthly"):
            raise OSError("api down")
        return [{"id": 1}, {"id": 2}]

    monkeypatch.setattr(handler, "post_json", report_fails)

    result = handler.lambda_handler({}, None)

    assert result["ok"] is False
    assert result["alerts_scanned"] == 2


def test_post_json_posts_json_to_the_url(monkeypatch):
    sent: list[Request] = []

    class FakeResponse:
        def read(self) -> bytes:
            return json.dumps([{"id": 7}]).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *exc_info) -> None:
            return None

    def fake_urlopen(request: Request, timeout: int):
        sent.append(request)
        return FakeResponse()

    monkeypatch.setattr(handler.urllib.request, "urlopen", fake_urlopen)

    assert handler.post_json("http://api.test:8000/api/alerts/scan", {"a": 1}) == [{"id": 7}]
    request = sent[0]
    assert request.full_url == "http://api.test:8000/api/alerts/scan"
    assert request.get_method() == "POST"
    assert request.get_header("Content-type") == "application/json"
    assert json.loads(request.data) == {"a": 1}


def test_post_json_returns_none_for_an_empty_body(monkeypatch):
    class EmptyResponse:
        def read(self) -> bytes:
            return b""

        def __enter__(self):
            return self

        def __exit__(self, *exc_info) -> None:
            return None

    monkeypatch.setattr(
        handler.urllib.request, "urlopen", lambda request, timeout: EmptyResponse()
    )

    assert handler.post_json("http://api.test:8000/api/alerts/scan") is None
