"""Scheduled Lambda: scan for anomalies and archive the monthly report.

Triggered once a day by the ``richfinance-daily-audit`` EventBridge rule. It only
talks to the FastAPI backend over HTTP, so the zip installed by floci works
unchanged in a real Lambda. Stdlib only: no dependencies to package.

``RICHFINANCE_API_URL`` selects the backend (default
``http://host.docker.internal:8000``, which is where a Lambda container running
inside floci reaches uvicorn on the host).
"""

import json
import os
import urllib.request
from datetime import date

DEFAULT_API_URL = "http://host.docker.internal:8000"
REQUEST_TIMEOUT_SECONDS = 30


def current_month() -> str:
    """The ``YYYY-MM`` month the report covers."""
    return date.today().strftime("%Y-%m")


def post_json(url: str, payload: dict | None = None) -> object:
    """POST ``payload`` as JSON and return the decoded response body."""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload if payload is not None else {}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        body = response.read()
    return json.loads(body) if body else None


def lambda_handler(event, context) -> dict:
    """Run the alert scan and the monthly report, returning a summary for the logs."""
    base_url = os.getenv("RICHFINANCE_API_URL", DEFAULT_API_URL).rstrip("/")
    month = current_month()
    alerts_scanned = 0
    try:
        alerts = post_json(f"{base_url}/api/alerts/scan")
        alerts_scanned = len(alerts) if isinstance(alerts, list) else 0
        post_json(f"{base_url}/api/reports/generate-monthly", {"month": month})
    except (OSError, ValueError) as exc:  # urllib raises URLError/HTTPError here
        print(f"monthly audit failed: {exc}")
        return {
            "statusCode": 502,
            "alerts_scanned": alerts_scanned,
            "report_month": month,
            "ok": False,
        }
    return {
        "statusCode": 200,
        "alerts_scanned": alerts_scanned,
        "report_month": month,
        "ok": True,
    }
