"""Test two calls through the same WSGI endpoints as the handler screen."""

import base64
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from vericlaim.ui import handler_app


class DeskTests(TestCase):
    """Drive the desk API against a private database and the public cases."""

    def setUp(self) -> None:
        """Create isolated storage for a desk session."""
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = handler_app(Path("data"), Path(directory.name) / "db")
        self.claim_id = "CLM-SYN-002"

    def api(self, payload: dict[str, object] | None = None,
            status: int = 200) -> dict[str, Any]:
        """Call the JSON endpoint and assert its HTTP status."""
        body = json.dumps(payload).encode()
        env = {"REQUEST_METHOD": "GET" if payload is None else "POST",
               "PATH_INFO": "/api/claim",
               "QUERY_STRING": "id=" + self.claim_id,
               "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": len(body),
               "wsgi.input": io.BytesIO(body)}
        response = Mock()
        result = json.loads(b"".join(self.app(env, response)))
        self.assertEqual(response.call_args.args[0].split()[0], str(status),
                         result)
        assert isinstance(result, dict)
        return result

    def start(self) -> str:
        """Open one synthetic call and return its identifier."""
        key = str(uuid4())
        action: dict[str, object] = {"kind": "start", "event_id": key,
                                     "call_id": key}
        self.api(action)
        self.assertEqual(self.api(action)["active_call"], key)
        return key

    def test_two_calls(self) -> None:
        """Keep the original turn, carry the handoff and close one request."""
        key = self.start()
        turn: dict[str, object] = {
            "kind": "turn", "event_id": str(uuid4()), "call_id": key,
            "origin": "demo", "text": "The garage sent the estimate Monday.",
        }
        self.api(turn)
        self.api(turn)
        correction = dict(turn, event_id=str(uuid4()), origin="typed",
                          replaces=turn["event_id"], text="It was Tuesday.")
        data = self.api(correction)
        self.assertEqual(len(data["call_history"]), 3)
        turns = [e for e in data["evidences"]
                 if e["attributes"]["field"] == "caller_statement"]
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0]["attributes"]["value"], "It was Tuesday.")
        self.api(dict(correction, event_id=str(uuid4())), 400)
        self.api({"kind": "requested"})
        self.api({"kind": "end", "event_id": str(uuid4()), "call_id": key,
                  "text": "Verify garage estimate", "owner": "Garage"})
        self.api(dict(turn, event_id=str(uuid4())), 400)
        reopened = self.api()
        self.assertFalse(reopened["active_call"])
        self.assertEqual(reopened["call_history"][-1]["owner"], "Garage")
        self.assertEqual(reopened["estimate_request_history"][-1]["status"],
                         "requested")
        self.start()
        content = Path("data/demo-callback/estimate-002.txt").read_bytes()
        attach: dict[str, object] = {
            "kind": "upload", "name": "estimate-002.txt",
            "content": base64.b64encode(content).decode("ascii"),
        }
        data = self.api(attach)
        self.assertEqual(data["intake_issues"], [])
        self.assertIsNone(data["suggestion"])
        self.assertEqual(data["estimate_request_history"][-1]["status"],
                         "verified")
        self.assertEqual(self.api(attach), self.api())
        self.claim_id = "CLM-SYN-003"
        other = self.api()
        self.assertEqual(other["call_history"], [])
        self.assertEqual(other["suggestion"]["citations"],
                         ["ev-declared-minor", "ev-estimate-total-minor"])

    def test_correction_updates_suggestion(self) -> None:
        """Retire a superseded amount and keep the signed claim intact."""
        self.claim_id = "CLM-SYN-001"
        key = self.start()
        turn: dict[str, object] = {
            "kind": "turn", "event_id": str(uuid4()), "call_id": key,
            "origin": "typed", "text": "The repair estimate is EUR 9800.",
        }
        result = self.api(turn)
        citation = result["suggestion"]["citations"][0]
        self.assertIn("reported-total", citation)
        result = self.api(dict(turn, event_id=str(uuid4()),
                               replaces=turn["event_id"],
                               text="The repair estimate is EUR 1850."))
        self.assertIsNone(result["suggestion"])
        self.assertNotIn(citation, [e["evidence_id"]
                                    for e in result["evidences"]])
        result = self.api(dict(turn, event_id=str(uuid4()),
                               text="The repair estimate is not EUR 4500."))
        self.assertIsNone(result["suggestion"])

    def test_failed_upload_and_cross_claim_action(self) -> None:
        """Keep invalid uploads and other claims out of the case."""
        key = self.start()
        self.api({"kind": "upload", "name": "estimate.pdf",
                  "content": "YmFk"}, 400)
        self.assertEqual(self.api()["estimate_request_history"][-1]["status"],
                         "needed")
        self.claim_id = "CLM-SYN-001"
        self.api({"kind": "turn", "call_id": key, "event_id": str(uuid4()),
                  "origin": "typed", "text": "Unrelated caller"}, 400)
        self.assertEqual(self.api()["call_history"], [])

    def test_invalid_dictation(self) -> None:
        """Reject empty, silent, truncated or oversized recordings."""
        for size, clip in [(0, b""), (32000, bytes(32000)), (4000, b"x"),
                           (960002, b"")]:
            response = Mock()
            env = {"REQUEST_METHOD": "POST", "PATH_INFO": "/api/transcribe",
                   "CONTENT_TYPE": "application/octet-stream",
                   "CONTENT_LENGTH": str(size),
                   "wsgi.input": io.BytesIO(clip)}
            result = json.loads(b"".join(self.app(env, response)))
            self.assertEqual(response.call_args.args[0], "400 Bad Request")
            self.assertTrue(result["error"])

    def test_dictation_language(self) -> None:
        """Route both languages without saving call events."""
        clip = b"\x00\x40\x00\xc0" * 1600
        env = {"REQUEST_METHOD": "POST", "PATH_INFO": "/api/transcribe",
               "CONTENT_TYPE": "application/octet-stream",
               "CONTENT_LENGTH": str(len(clip))}
        with patch("vericlaim.speech._decoder") as decoder:
            decode = decoder.return_value.transcribe
            decode.return_value = [Mock(text=" Le devis est arrivé. ")]
            for query, lang in [("language=fr", "fr"), ("", "en")]:
                response = Mock()
                request = dict(env, QUERY_STRING=query)
                parts = self.app({**request, "wsgi.input": io.BytesIO(clip)},
                                 response)
                self.assertEqual(json.loads(b"".join(parts))["text"],
                                 "Le devis est arrivé.")
                self.assertEqual(decode.call_args.kwargs["language"], lang)
            invalid = dict(env, QUERY_STRING="language=invalid")
            response = Mock()
            list(self.app({**invalid, "wsgi.input": io.BytesIO(clip)},
                          response))
            self.assertEqual(response.call_args.args[0], "400 Bad Request")
            self.assertEqual(decode.call_count, 2)
        self.assertEqual(self.api()["call_history"], [])

    def test_static_assets(self) -> None:
        """Serve the workspace and its packaged browser resources."""
        for path in ("/", "/app.js", "/recorder.js", "/style.css"):
            response = Mock()
            data = b"".join(self.app({"REQUEST_METHOD": "GET",
                                      "PATH_INFO": path}, response))
            self.assertTrue(data)
            self.assertEqual(response.call_args.args[0], "200 OK")
