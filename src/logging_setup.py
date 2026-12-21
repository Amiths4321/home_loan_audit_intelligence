"""Structured JSON logging with redaction, optionally shipped to Logstash.

    from src.logging_setup import configure_logging
    configure_logging("api")

Every record is passed through heron_hardening.RedactingFilter (secrets, URL
credentials, PAN/Aadhaar/account/mobile masking) and its structured fields
through src.security.redaction.sanitize_fields. Output goes to stdout as one JSON
object per line. If LOGSTASH_HOST is set, records are also sent to Logstash
(TCP, json_lines) through a bounded queue and a background thread, so a slow or
absent log server never blocks or breaks the application; records are dropped
(and counted) instead.
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import queue
import socket
import sys
import time
from datetime import datetime, timezone

import heron_hardening as hh
from src.security.redaction import sanitize_fields

_CONFIGURED = False
_STD_ATTRS = set(vars(logging.LogRecord("x", 0, "", 0, "", (), None))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service
        self.environment = os.environ.get("APP_ENV") or os.environ.get("HERON_ENV") or "development"

    def format(self, record: logging.LogRecord) -> str:
        msg = record.getMessage()
        doc: dict = {}
        if msg.startswith("{") and msg.endswith("}"):  # middleware already logs JSON
            try:
                parsed = json.loads(msg)
                if isinstance(parsed, dict):
                    doc.update(parsed)
                    msg = str(parsed.get("operation", ""))
            except ValueError:
                pass
        extras = {k: v for k, v in record.__dict__.items() if k not in _STD_ATTRS and not k.startswith("_")}
        doc.update(extras)
        out = sanitize_fields(doc)
        out.update(
            {
                "@timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
                "level": record.levelname,
                "logger": record.name,
                "service": self.service,
                "environment": self.environment,
                "message": msg,
            }
        )
        if record.exc_info:
            # type only: tracebacks can embed data values
            out["exception_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(out, default=str)


class TcpJsonHandler(logging.Handler):
    """Newline-delimited JSON to Logstash; never raises, never blocks the caller."""

    dropped = 0

    def __init__(self, host: str, port: int):
        super().__init__()
        self.addr = (host, port)
        self.sock: socket.socket | None = None
        self.retry_at = 0.0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if self.sock is None:
                if time.monotonic() < self.retry_at:
                    TcpJsonHandler.dropped += 1
                    return
                self.sock = socket.create_connection(self.addr, timeout=2)
                self.sock.settimeout(2)
            self.sock.sendall((self.format(record) + "\n").encode("utf-8"))
        except OSError:
            TcpJsonHandler.dropped += 1
            self.retry_at = time.monotonic() + 5
            try:
                if self.sock:
                    self.sock.close()
            finally:
                self.sock = None


def configure_logging(service: str, level: str | None = None) -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    _CONFIGURED = True
    root = logging.getLogger()
    root.setLevel((level or os.environ.get("LOG_LEVEL", "INFO")).upper())
    fmt = JsonFormatter(service)
    redact = hh.RedactingFilter()

    stdout = logging.StreamHandler(sys.stdout)
    stdout.setFormatter(fmt)
    handlers: list[logging.Handler] = [stdout]

    host = os.environ.get("LOGSTASH_HOST", "").strip()
    if host:
        tcp = TcpJsonHandler(host, int(os.environ.get("LOGSTASH_PORT", "5044")))
        tcp.setFormatter(fmt)
        q: queue.Queue = queue.Queue(maxsize=10000)
        listener = logging.handlers.QueueListener(q, tcp, respect_handler_level=True)
        listener.start()
        handlers.append(_NonBlockingQueueHandler(q))
    for h in handlers:
        h.addFilter(redact)
    root.handlers[:] = handlers
    for noisy in ("uvicorn.access",):
        logging.getLogger(noisy).handlers.clear()  # request lines come from the middleware


class _NonBlockingQueueHandler(logging.handlers.QueueHandler):
    def enqueue(self, record):
        try:
            self.queue.put_nowait(record)
        except queue.Full:
            TcpJsonHandler.dropped += 1
