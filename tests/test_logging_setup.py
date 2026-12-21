import json
import logging
import socket
import threading
import time

import src.logging_setup as ls


def _record(msg, **extra):
    r = logging.LogRecord("t", logging.INFO, __file__, 1, msg, (), None)
    r.__dict__.update(extra)
    return r


def _fresh_root(monkeypatch):
    root = logging.getLogger()
    saved = root.handlers[:]
    monkeypatch.setattr(logging.root.manager, "disable", 0)  # other tests call logging.disable()
    monkeypatch.setattr(ls, "_CONFIGURED", False)
    return root, saved


def test_json_output_is_redacted():
    from heron_hardening import RedactingFilter

    f = ls.JsonFormatter("api")
    rec = _record("login password=hunter2 db postgresql://u:pw123@h/d PAN ABCDE1234F", token="abc", user="u1")
    RedactingFilter().filter(rec)
    out = json.loads(f.format(rec))
    blob = json.dumps(out)
    assert "hunter2" not in blob and "pw123" not in blob and "ABCDE1234F" not in blob
    assert out["token"] == "[REDACTED]" and out["service"] == "api" and out["user"] == "u1"
    assert "@timestamp" in out and out["level"] == "INFO"


def test_middleware_json_is_merged_and_sanitised():
    f = ls.JsonFormatter("api")
    msg = json.dumps({"operation": "GET /x", "status_code": 401, "authorization": "Bearer zzz"})
    out = json.loads(f.format(_record(msg)))
    assert out["status_code"] == 401 and out["authorization"] == "[REDACTED]" and out["message"] == "GET /x"


def test_ships_to_logstash_and_never_blocks(monkeypatch):
    got = []
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def serve():
        c, _ = srv.accept()
        buf = b""
        c.settimeout(3)
        try:
            while b"\n" not in buf:
                buf += c.recv(65536)
        except OSError:
            pass
        got.append(buf)

    threading.Thread(target=serve, daemon=True).start()
    root, saved = _fresh_root(monkeypatch)
    monkeypatch.setenv("LOGSTASH_HOST", "127.0.0.1")
    monkeypatch.setenv("LOGSTASH_PORT", str(srv.getsockname()[1]))
    try:
        ls.configure_logging("worker")
        logging.getLogger("x").warning("hello password=s3cret")
        for _ in range(50):
            if got:
                break
            time.sleep(0.1)
    finally:
        root.handlers[:] = saved
    line = json.loads(got[0].decode().splitlines()[0])
    assert line["service"] == "worker" and "s3cret" not in json.dumps(line)


def test_unreachable_logstash_does_not_block_or_raise(monkeypatch):
    root, saved = _fresh_root(monkeypatch)
    monkeypatch.setenv("LOGSTASH_HOST", "127.0.0.1")
    monkeypatch.setenv("LOGSTASH_PORT", "1")
    try:
        ls.configure_logging("ui")
        t = time.monotonic()
        for _ in range(200):
            logging.getLogger("x").info("m")
        assert time.monotonic() - t < 3
    finally:
        root.handlers[:] = saved
