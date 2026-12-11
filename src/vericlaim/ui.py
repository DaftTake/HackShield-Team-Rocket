"""Serve the local claims desk and its claim-scoped JSON API."""

from __future__ import annotations
import argparse
import base64
import json
import sqlite3
import sys
from http import HTTPStatus
from importlib.resources import files
from pathlib import Path
from typing import Callable, Iterable, TYPE_CHECKING
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server

if TYPE_CHECKING:
    from _typeshed.wsgi import StartResponse, WSGIEnvironment

from .attachments import Upload
from .calls import CallAction
from .intake import record, string
from .source_view import inspect_source
from .speech import transcribe
from .store import callback_snapshot


def handler_app(
    root: Path, database: Path,
) -> Callable[[WSGIEnvironment, StartResponse], Iterable[bytes]]:
    """Build the local desk using the shared intake service."""
    assets = files("vericlaim").joinpath("desk")

    def serve(env: WSGIEnvironment, respond: StartResponse) -> Iterable[bytes]:
        """Handle one read or mutation with an explicit JSON error response."""
        status = HTTPStatus.OK
        mime = "application/json"
        try:
            method = env["REQUEST_METHOD"]
            path = env["PATH_INFO"]
            if path in {"/", "/app.js", "/recorder.js", "/style.css"} \
                    and method == "GET":
                name, mime = {
                    "/": ("index.html", "text/html"),
                    "/app.js": ("app.js", "text/javascript"),
                    "/recorder.js": ("recorder.js", "text/javascript"),
                    "/style.css": ("style.css", "text/css"),
                }[path]
                body = assets.joinpath(name).read_bytes()
            elif path == "/api/transcribe" and method == "POST":
                if env.get("CONTENT_TYPE") != "application/octet-stream":
                    raise ValueError("Send raw mono 16 kHz PCM audio.")
                size = int(env.get("CONTENT_LENGTH") or "0")
                language = parse_qs(env.get("QUERY_STRING", ""),
                                    keep_blank_values=True).get(
                                        "language", ["en"])[0]
                words = transcribe(env["wsgi.input"], size, language)
                body = json.dumps({"text": words}).encode()
            elif path == "/api/claims" and method == "GET":
                claims_path = root / "synthetic-dataset" / "claims.json"
                if claims_path.is_file():
                    claims = json.loads(
                        claims_path.read_text(encoding="utf-8")
                    )
                    body = json.dumps(
                        {"claims": [item["claim_id"] for item in claims]}
                    ).encode()
                else:
                    body = json.dumps({"claims": ["CLM-DEMO-001"]}).encode()
            elif path == "/api/source" and method == "GET":
                query = parse_qs(env["QUERY_STRING"])
                excerpt = inspect_source(root, database,
                                         query.get("id", [""])[0],
                                         query.get("evidence", [""])[0],
                                         query.get("revision", [""])[0])
                body = json.dumps(excerpt).encode()
            elif path == "/api/claim" and method in {"GET", "POST"}:
                claim_id = parse_qs(env["QUERY_STRING"]).get("id", [""])[0]
                request: dict[str, object] = {}
                if method == "POST":
                    if env.get("CONTENT_TYPE") != "application/json":
                        raise ValueError("Send a JSON request")
                    size = int(env.get("CONTENT_LENGTH") or "0")
                    if not 0 < size <= 3 * 1024 * 1024:
                        raise ValueError("Request exceeds the size limit")
                    request = record(json.loads(env["wsgi.input"].read(size)))
                result = apply_request(root, database, claim_id, request)
                body = json.dumps(result).encode()
            else:
                status = HTTPStatus.NOT_FOUND
                body = b'{"error":"Unknown endpoint"}'
        except (ValueError, OSError, sqlite3.Error, RuntimeError) as exc:
            status = HTTPStatus.BAD_REQUEST
            mime = "application/json"
            body = json.dumps({"error": str(exc)}).encode()
        respond(f"{status.value} {status.phrase}",
                [("Content-Type", mime + "; charset=utf-8"),
                 ("Content-Length", str(len(body))),
                 ("Cache-Control", "no-store")])
        return [body]

    return serve


def apply_request(root: Path, database: Path, claim_id: str,
                  request: dict[str, object]) -> dict[str, object]:
    """Apply a desk action to the selected claim."""
    action = None
    upload: Upload | None = None
    kind = request.get("kind")
    if kind == "upload":
        upload = {"name": string(request.get("name")),
                  "content": base64.b64decode(string(request.get("content")),
                                              validate=True)}
    elif kind in ("start", "turn", "end"):
        optional = {}
        for field in ("text", "origin", "replaces", "owner"):
            value = request.get(field, "")
            if not isinstance(value, str):
                raise ValueError(f"Invalid {field}")
            optional[field] = value
        action = CallAction(string(kind), string(request.get("event_id")),
                            string(request.get("call_id")), **optional)
    elif request and kind != "requested":
        raise ValueError("Unknown action")
    return callback_snapshot(root, claim_id, database, kind == "requested",
                             action, upload)


def main(argv: list[str] | None = None) -> int:
    """Start the local synthetic claims desk until interrupted."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--case-db", type=Path, default=Path("desk.sqlite"))
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("Port must be between 0 and 65535")
    try:
        with make_server("127.0.0.1", args.port,
                         handler_app(args.data, args.case_db)) as server:
            print(f"Claims desk: http://127.0.0.1:{server.server_port}",
                  flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        print(f"Cannot start desk: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
