"""Error reporting for holmes and holmes-slack: our GlitchTip, never sentry.io.

Decision 0757 of tamy-consultant. The upstream init in server.py only runs with
ENABLE_TELEMETRY on an official release, which our image never is, so the Tamy
services start the SDK here whenever SENTRY_DSN is set.
"""

from __future__ import annotations

import logging
import os
import re
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


def _is_paid_sentry(dsn: str) -> bool:
    host = (urlparse(dsn).hostname or "").lower()
    return host == "sentry.io" or host.endswith(".sentry.io")


# Socket Mode reconnects log one ERROR per attempt with a fresh session id in the
# text. GlitchTip groups by title, so a reconnect loop became one issue (and one
# Slack alert) per attempt: 3,600+ in a day. Same cause, same fingerprint.
_SOCKET_MODE_LOGGERS = ("slack_bolt", "slack_sdk")
_SESSION_ID = re.compile(r"\(session id: [0-9a-f-]+,? ?")


def before_send(event: dict, hint: dict) -> dict:
    if not str(event.get("logger", "")).startswith(_SOCKET_MODE_LOGGERS):
        return event
    entry = event.get("logentry") or {}
    text = _SESSION_ID.sub("(", entry.get("formatted") or entry.get("message") or "")
    # Keep the error type in the fingerprint so a different failure is a new issue.
    error = re.search(r"error: (\w+)", text)
    event["fingerprint"] = ["slack-socket-mode", error.group(1) if error else "unknown"]
    event["logentry"] = {**entry, "message": text, "formatted": text}
    event["message"] = text
    return event


def init_error_reporting(service: str) -> None:
    dsn = os.environ.get("SENTRY_DSN", "")
    if not dsn:
        return
    if _is_paid_sentry(dsn):
        logger.error(
            "SENTRY_DSN points to sentry.io; errors go to our GlitchTip only. "
            "Error reporting not started."
        )
        return

    import sentry_sdk

    sentry_sdk.init(
        dsn=dsn,
        server_name=service,
        environment=os.environ.get("SENTRY_ENVIRONMENT"),
        before_send=before_send,
        traces_sample_rate=0.0,
        profiles_sample_rate=0.0,
        # A ticket and a Slack thread carry the customer's words.
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
    )
    logger.info("Error reporting started for %s", service)
