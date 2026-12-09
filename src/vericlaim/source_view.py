"""Resolve current claim evidence to an excerpt of the original source."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Mapping

from .pdf import read_pages
from .store import callback_snapshot


def json_excerpt(path: Path, pointer: str) -> str:
    """Read the JSON value identified by the intake-generated pointer."""
    with path.open(encoding="utf-8") as source:
        value: object = json.load(source)
    for token in pointer.removeprefix("/").split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif (isinstance(value, list) and key.isdecimal()
              and int(key) < len(value)):
            value = value[int(key)]
        else:
            raise ValueError("The cited JSON field is no longer available")
    return json.dumps(value, ensure_ascii=False, indent=2)


def document_line(path: Path, anchor: str) -> str:
    """Read the exact TXT line or PDF page and line named in a citation."""
    match = re.fullmatch(r"(?:page=([1-9]\d*)&)?line=([1-9]\d*)", anchor)
    if match is None:
        raise ValueError("Unrecognized document citation")
    page, line = match.groups()
    pages = (read_pages(path) if page else [path.read_text(encoding="utf-8")])
    try:
        return pages[int(page or 1) - 1].splitlines()[int(line) - 1]
    except IndexError as exc:
        raise ValueError("The cited document line is unavailable") from exc


def received_line(database: Path, claim_id: str, source: str,
                  anchor: str) -> str:
    """Resolve a callback estimate against its stored original bytes."""
    with closing(sqlite3.connect(database)) as db:
        row = db.execute("SELECT name, digest, content "
                         "FROM received_estimates WHERE claim_id = ?",
                         (claim_id,)).fetchone()
    if not row or source != f"received/{claim_id}/{row[1]}/{row[0]}":
        raise ValueError("Estimate is unavailable for this claim")
    content: bytes = row[2]
    if hashlib.sha256(content).hexdigest() != row[1]:
        raise ValueError("Stored estimate fingerprint mismatch")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / ("estimate" + Path(row[0]).suffix.lower())
        path.write_bytes(content)
        return document_line(path, anchor)


def inspect_source(root: Path, database: Path, claim_id: str,
                   evidence_id: str, revision: str) -> Mapping[str, str]:
    """Resolve one authorized evidence ID from the current claim revision."""
    current = callback_snapshot(root, claim_id, database)
    if current["snapshot_hash"] != revision:
        raise ValueError("Evidence changed. Reopen the claim to inspect it.")
    items = current["evidences"]
    assert isinstance(items, list)
    item = next((e for e in items if e["evidence_id"] == evidence_id), None)
    if item is None:
        raise ValueError("Evidence ID is absent from the current claim")
    ref: str = item["source_ref"]
    source, _, anchor = ref.partition("#")
    if source.startswith("call/"):
        events = current["call_history"]
        assert isinstance(events, list)
        turn = next((e for e in events if e["kind"] == "turn" and
                     ref == f"call/{e['call_id']}#turn={e['event_id']}"), None)
        if turn is None:
            raise ValueError("The cited call turn is unavailable")
        excerpt: str = turn["text"]
    elif source.startswith("received/"):
        excerpt = received_line(database, claim_id, source, anchor)
    else:
        path = (root / source).resolve()
        path.relative_to(root.resolve())
        excerpt = (json_excerpt(path, anchor) if anchor.startswith("/")
                   else document_line(path, anchor))
    quote = item["attributes"].get("quote")
    if quote is not None and quote != excerpt:
        raise ValueError("The source changed. Reopen the claim to refresh.")
    return {"source_ref": ref, "excerpt": excerpt, "evidence_id": evidence_id}
