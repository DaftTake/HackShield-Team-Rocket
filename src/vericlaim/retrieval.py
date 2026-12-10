"""Deterministic contract clause parsing, SQLite FTS5 BM25 retrieval, and applicability verification.

This module intentionally performs retrieval and factual qualifier verification only.
It never computes coverage decisions (``covered``, ``not_covered``, ``undetermined``).
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Mapping, Sequence


class FTS5UnavailableError(RuntimeError):
    """Raised when SQLite FTS5 is unavailable in the active Python environment."""


class ContractVersionMismatchError(ValueError):
    """Raised when a clause candidate does not match the expected contract version or hash."""


class ClauseVerificationError(ValueError):
    """Raised when a candidate clause fails verbatim corpus or anchor verification."""


_CLAUSE_HEADING_RE = re.compile(
    r"^##\s+Clause\s+(C-\d+)\s*[-\u2013\u2014]\s*(.+?)\s*$",
    re.IGNORECASE,
)
_CLAUSE_ID_RE = re.compile(r"^C-\d+$")
_WORD_RE = re.compile(r"[a-z0-9]+")
_NEGATED_COLLISION_RE = re.compile(
    r"\b(?:"
    r"without(?:\s+(?:an?|any|insured))?\s+collision|"
    r"no(?:\s+(?:insured))?\s+collision|"
    r"not(?:\s+(?:a|an|any|insured))?\s+collision|"
    r"sans(?:\s+(?:une?|aucune))?\s+collision|"
    r"aucune\s+collision|"
    r"pas\s+de\s+collision"
    r")\b"
)

_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "au",
        "aux",
        "avec",
        "by",
        "c",
        "d",
        "dans",
        "de",
        "des",
        "du",
        "en",
        "et",
        "for",
        "in",
        "is",
        "j",
        "l",
        "la",
        "le",
        "les",
        "m",
        "n",
        "of",
        "on",
        "or",
        "ou",
        "par",
        "pour",
        "qu",
        "s",
        "sur",
        "t",
        "the",
        "to",
        "un",
        "une",
    }
)

_NEGATION_MARKERS: tuple[str, ...] = (
    "without an insured collision",
    "without collision",
    "sans collision",
    "does not prove",
    "not, by itself",
    "without",
    "sans",
    "not",
    "no",
    "aucun",
    "aucune",
    "ne pas",
)

_QUALIFIER_PHRASES: tuple[str, ...] = (
    "without an insured collision",
    "without collision",
    "sans collision",
    "between the policy effective dates",
    "consistent with the declared event",
    "when a covered claim is accepted",
)

# Reviewed French -> English domain vocabulary mapping.
# Keys must be lowercase, accent-folded, single-space separated.
REVIEWED_PHRASE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "panne mecanique": ("mechanical", "failure"),
    "dommages collision": ("collision", "damage"),
    "devis de reparation": ("repair", "estimate"),
    "sans collision": ("without", "collision"),
    "responsabilite civile": ("third", "party", "liability"),
    "date d effet": ("effective", "dates"),
    "dates d effet": ("effective", "dates"),
}

REVIEWED_TOKEN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "franchise": ("deductible",),
    "sinistre": ("incident",),
    "devis": ("repair", "estimate"),
    "reparation": ("repair",),
    "preuve": ("evidence",),
    "preuves": ("evidence",),
    "justificatif": ("evidence",),
    "fraude": ("fraud",),
    "contradiction": ("contradictions",),
    "contradictions": ("contradictions",),
    "moteur": ("engine",),
    "panne": ("failure",),
    "mecanique": ("mechanical",),
    "exclu": ("excluded",),
    "exclusion": ("excluded",),
    "couvert": ("covered",),
    "couverte": ("covered",),
    "garantie": ("coverage",),
    "dommage": ("damage",),
    "dommages": ("damage",),
    "montant": ("amount",),
}


@dataclass(frozen=True)
class ContractClause:
    """A complete contract clause parsed verbatim from a Markdown policy contract."""

    clause_id: str
    title: str
    body: str
    raw_text: str
    source_anchor: str
    line_start: int
    line_end: int
    contract_version: str
    contract_hash: str


@dataclass(frozen=True)
class RetrievalQuery:
    """Normalized search query with preserved negation/qualifier metadata."""

    name: str
    raw_query: str
    fts_expression: str
    expanded_terms: tuple[str, ...]
    negations_present: tuple[str, ...] = ()
    qualifiers_present: tuple[str, ...] = ()


@dataclass(frozen=True)
class ClauseCandidate:
    """A deduplicated candidate clause returned from retrieval."""

    clause: ContractClause
    bm25_score: float
    rank: int
    matched_queries: tuple[str, ...]
    query_ranks: dict[str, int] = field(default_factory=dict)
    retrieval_method: Literal["bm25", "full_scan_fallback"] = "bm25"


@dataclass(frozen=True)
class VerifiedClause:
    """A clause verified against the contract corpus and factual applicability qualifiers.

    ``applicable`` indicates the clause governs/is citable for the claim scenario.
    ``prerequisites_satisfied`` indicates whether all clause-level factual qualifiers
    checked so far are satisfied (``False`` when ``missing_qualifiers`` is non-empty).
    """

    clause: ContractClause
    applicable: bool
    verification_reason: str
    prerequisites_satisfied: bool = True
    matched_qualifiers: tuple[str, ...] = ()
    missing_qualifiers: tuple[str, ...] = ()
    retrieval_method: Literal["bm25", "full_scan_fallback"] = "bm25"
    bm25_score: float | None = None
    query_ranks: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class RetrievalResult:
    """Complete output of contract clause retrieval and applicability verification."""

    contract_version: str
    contract_hash: str
    queries_executed: tuple[RetrievalQuery, ...]
    candidates: tuple[ClauseCandidate, ...]
    verified_clauses: tuple[VerifiedClause, ...]
    fallback_recovered_ids: tuple[str, ...]
    bm25_recall_ids: tuple[str, ...]


def ensure_fts5_available() -> None:
    """Verify that SQLite FTS5 is compiled and operational; raise explicitly otherwise."""
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE _fts5_probe USING fts5(title, body)")
    except sqlite3.Error as exc:
        raise FTS5UnavailableError(
            "SQLite FTS5 extension is required for BM25 contract retrieval "
            f"and is not available: {exc}"
        ) from exc
    finally:
        if conn is not None:
            conn.close()


def _fold_accents(text: str) -> str:
    """Lowercase and strip diacritics for accent-insensitive synonym matching."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def parse_contract_clauses(
    contract_path: Path,
    contract_version: str = "synthetic-v1",
) -> list[ContractClause]:
    """Parse a Markdown contract into complete clauses with SHA-256 hash and anchors."""
    if not contract_path.exists():
        raise FileNotFoundError(f"Contract file not found: {contract_path}")

    raw_bytes = contract_path.read_bytes()
    contract_hash = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode("utf-8")
    lines = text.splitlines()

    headings: list[tuple[int, str, str]] = []
    for idx, line in enumerate(lines, start=1):
        match = _CLAUSE_HEADING_RE.match(line)
        if match:
            clause_id = match.group(1).upper()
            title = match.group(2).strip()
            headings.append((idx, clause_id, title))

    if not headings:
        raise ValueError(f"No clauses matching '## Clause C-XX - Title' found in {contract_path}")

    clauses: list[ContractClause] = []
    seen_ids: set[str] = set()

    for pos, (start_line, clause_id, title) in enumerate(headings):
        if clause_id in seen_ids:
            raise ValueError(f"Duplicate clause_id '{clause_id}' in {contract_path}")
        seen_ids.add(clause_id)

        next_start = headings[pos + 1][0] - 1 if pos + 1 < len(headings) else len(lines)
        # Trim trailing blank lines belonging to inter-section spacing.
        end_line = next_start
        while end_line > start_line and not lines[end_line - 1].strip():
            end_line -= 1

        section_lines = lines[start_line - 1 : end_line]
        raw_text = "\n".join(section_lines)
        body_lines = section_lines[1:]
        while body_lines and not body_lines[0].strip():
            body_lines = body_lines[1:]
        body = "\n".join(body_lines).strip()

        if not body:
            raise ValueError(f"Clause '{clause_id}' in {contract_path} has an empty body")

        clauses.append(
            ContractClause(
                clause_id=clause_id,
                title=title,
                body=body,
                raw_text=raw_text,
                source_anchor=f"{contract_path.name}#{clause_id}",
                line_start=start_line,
                line_end=end_line,
                contract_version=contract_version,
                contract_hash=contract_hash,
            )
        )

    return clauses


def normalize_and_expand_query(raw_query: str, name: str = "query") -> RetrievalQuery:
    """Normalize a query, expand reviewed FR/EN synonyms, and preserve negation metadata."""
    folded = _fold_accents(raw_query)
    # Normalize straight and typographic apostrophes to spaces so French elisions
    # such as "date d'effet" / "date d’effet" match reviewed multi-word phrases.
    apostrophe_normalized = re.sub(r"['\u2018\u2019\u02bc]", " ", folded)
    normalized_spaces = re.sub(r"\s+", " ", apostrophe_normalized).strip()

    negations = tuple(marker for marker in _NEGATION_MARKERS if re.search(rf"\b{re.escape(marker)}\b", normalized_spaces))
    qualifiers = tuple(phrase for phrase in _QUALIFIER_PHRASES if phrase in normalized_spaces)

    expanded_tokens: list[str] = []
    seen_tokens: set[str] = set()

    def _add_token(tok: str) -> None:
        if tok and tok not in _STOPWORDS and tok not in seen_tokens:
            seen_tokens.add(tok)
            expanded_tokens.append(tok)

    # First expand reviewed multi-word phrases while keeping original tokens as well.
    for phrase, replacements in REVIEWED_PHRASE_SYNONYMS.items():
        if re.search(rf"\b{re.escape(phrase)}\b", normalized_spaces):
            for repl in replacements:
                _add_token(repl)

    raw_tokens = _WORD_RE.findall(normalized_spaces)
    for token in raw_tokens:
        if token in REVIEWED_TOKEN_SYNONYMS:
            for repl in REVIEWED_TOKEN_SYNONYMS[token]:
                _add_token(repl)
        _add_token(token)

    if not expanded_tokens:
        raise ValueError(f"Query '{raw_query}' produced no searchable tokens")

    fts_expression = " OR ".join(f'"{tok}"' for tok in expanded_tokens)
    return RetrievalQuery(
        name=name,
        raw_query=raw_query,
        fts_expression=fts_expression,
        expanded_terms=tuple(expanded_tokens),
        negations_present=negations,
        qualifiers_present=qualifiers,
    )


class ContractClauseIndex:
    """SQLite FTS5 index over contract clauses weighted 2.0 (title) and 1.0 (body)."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        ensure_fts5_available()
        self._conn = sqlite3.connect(str(db_path))
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def __enter__(self) -> ContractClauseIndex:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._conn.close()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS clauses_meta (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                contract_version TEXT NOT NULL,
                contract_hash TEXT NOT NULL,
                clause_id TEXT NOT NULL,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                raw_text TEXT NOT NULL,
                source_anchor TEXT NOT NULL,
                line_start INTEGER NOT NULL,
                line_end INTEGER NOT NULL,
                UNIQUE(contract_version, contract_hash, clause_id)
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS clauses_fts USING fts5(
                title,
                body,
                content='clauses_meta',
                content_rowid='id',
                tokenize='unicode61'
            );
            """
        )

    def index_clauses(self, clauses: Sequence[ContractClause]) -> None:
        """Insert clauses into metadata and FTS5 tables idempotently per version and hash."""
        with self._conn:
            for clause in clauses:
                existing = self._conn.execute(
                    """
                    SELECT id FROM clauses_meta
                    WHERE contract_version = ? AND contract_hash = ? AND clause_id = ?
                    """,
                    (clause.contract_version, clause.contract_hash, clause.clause_id),
                ).fetchone()
                if existing is not None:
                    continue

                cursor = self._conn.execute(
                    """
                    INSERT INTO clauses_meta (
                        contract_version, contract_hash, clause_id, title, body,
                        raw_text, source_anchor, line_start, line_end
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        clause.contract_version,
                        clause.contract_hash,
                        clause.clause_id,
                        clause.title,
                        clause.body,
                        clause.raw_text,
                        clause.source_anchor,
                        clause.line_start,
                        clause.line_end,
                    ),
                )
                rowid = cursor.lastrowid
                self._conn.execute(
                    "INSERT INTO clauses_fts(rowid, title, body) VALUES (?, ?, ?)",
                    (rowid, clause.title, clause.body),
                )

    def search_single_query(
        self,
        query: RetrievalQuery | str,
        *,
        contract_version: str,
        contract_hash: str,
        top_k: int = 3,
    ) -> list[ClauseCandidate]:
        """Search a specific contract version+hash using SQLite BM25 (title=2.0, body=1.0)."""
        if top_k <= 0:
            raise ValueError("top_k must be positive")
        parsed_query = (
            normalize_and_expand_query(query)
            if isinstance(query, str)
            else query
        )
        rows = self._conn.execute(
            """
            SELECT m.clause_id, m.title, m.body, m.raw_text, m.source_anchor,
                   m.line_start, m.line_end, m.contract_version, m.contract_hash,
                   bm25(clauses_fts, 2.0, 1.0) AS score
            FROM clauses_fts
            JOIN clauses_meta m ON m.id = clauses_fts.rowid
            WHERE clauses_fts MATCH ?
              AND m.contract_version = ?
              AND m.contract_hash = ?
            ORDER BY score ASC, m.clause_id ASC
            LIMIT ?
            """,
            (parsed_query.fts_expression, contract_version, contract_hash, top_k),
        ).fetchall()

        results: list[ClauseCandidate] = []
        for idx, row in enumerate(rows, start=1):
            clause = ContractClause(
                clause_id=row["clause_id"],
                title=row["title"],
                body=row["body"],
                raw_text=row["raw_text"],
                source_anchor=row["source_anchor"],
                line_start=int(row["line_start"]),
                line_end=int(row["line_end"]),
                contract_version=row["contract_version"],
                contract_hash=row["contract_hash"],
            )
            results.append(
                ClauseCandidate(
                    clause=clause,
                    bm25_score=float(row["score"]),
                    rank=idx,
                    matched_queries=(parsed_query.name,),
                    query_ranks={parsed_query.name: idx},
                    retrieval_method="bm25",
                )
            )
        return results

    def search_queries(
        self,
        queries: Sequence[RetrievalQuery | str],
        *,
        contract_version: str,
        contract_hash: str,
        top_k: int = 3,
    ) -> list[ClauseCandidate]:
        """Run multiple queries, retain per-query ranks, and deduplicate by clause_id."""
        merged: dict[str, dict[str, Any]] = {}

        for idx, raw_q in enumerate(queries):
            parsed_q = (
                normalize_and_expand_query(raw_q, name=f"query-{idx + 1}")
                if isinstance(raw_q, str)
                else raw_q
            )
            hits = self.search_single_query(
                parsed_q,
                contract_version=contract_version,
                contract_hash=contract_hash,
                top_k=top_k,
            )
            for hit in hits:
                cid = hit.clause.clause_id
                if cid not in merged:
                    merged[cid] = {
                        "clause": hit.clause,
                        "best_score": hit.bm25_score,
                        "matched_queries": [parsed_q.name],
                        "query_ranks": dict(hit.query_ranks),
                    }
                else:
                    entry = merged[cid]
                    if hit.bm25_score < entry["best_score"]:
                        entry["best_score"] = hit.bm25_score
                    if parsed_q.name not in entry["matched_queries"]:
                        entry["matched_queries"].append(parsed_q.name)
                    entry["query_ranks"].update(hit.query_ranks)

        # Ascending BM25 score (lower is better), with clause_id ASC as stable tie-breaker.
        ordered = sorted(
            merged.values(),
            key=lambda item: (item["best_score"], item["clause"].clause_id),
        )
        return [
            ClauseCandidate(
                clause=item["clause"],
                bm25_score=item["best_score"],
                rank=pos,
                matched_queries=tuple(item["matched_queries"]),
                query_ranks=item["query_ranks"],
                retrieval_method="bm25",
            )
            for pos, item in enumerate(ordered, start=1)
        ]


def build_task_queries(facts: Mapping[str, Any]) -> list[RetrievalQuery]:
    """Build focused lexical retrieval queries from normalized claim/assessment facts."""
    queries: list[RetrievalQuery] = []
    incident_type = _fold_accents(str(facts.get("incident_type", "") or ""))
    description = _fold_accents(str(facts.get("incident_description", "") or ""))
    has_collision = facts.get("has_collision")
    without_collision = facts.get("without_collision")

    is_mechanical = (
        "mechanical" in incident_type
        or "panne mecanique" in incident_type
        or "engine failure" in description
        or without_collision is True
    )
    is_collision = (
        "collision" in incident_type
        or "dommages collision" in _fold_accents(str(facts.get("coverage", "") or ""))
        or has_collision is True
    )

    if is_collision:
        queries.append(
            normalize_and_expand_query(
                "collision damage covered effective dates",
                name="coverage",
            )
        )
    if is_mechanical:
        queries.append(
            normalize_and_expand_query(
                "mechanical failure without collision excluded",
                name="exclusion",
            )
        )
    if facts.get("has_repair_estimate") or facts.get("repair_claimed") or is_collision:
        queries.append(
            normalize_and_expand_query(
                "deductible accepted claim repair amount",
                name="deductible",
            )
        )
    if facts.get("missing_evidence"):
        queries.append(
            normalize_and_expand_query(
                "evidence requirement missing human review",
                name="evidence_requirement",
            )
        )
    if facts.get("has_contradictions"):
        queries.append(
            normalize_and_expand_query(
                "contradictions repair estimate fraud review",
                name="fraud_review",
            )
        )

    if not queries:
        queries.append(
            normalize_and_expand_query(
                str(facts.get("incident_description") or "collision damage evidence"),
                name="general",
            )
        )
    return queries


def _evaluate_clause_qualifiers(
    clause: ContractClause,
    facts: Mapping[str, Any],
) -> tuple[bool, bool, str, tuple[str, ...], tuple[str, ...]]:
    """Evaluate governing applicability and factual prerequisites for a verified clause.

    Returns ``(applicable, prerequisites_satisfied, reason, matched_qualifiers, missing_qualifiers)``.
    Never produces a coverage decision.
    """
    cid = clause.clause_id
    incident_type = _fold_accents(str(facts.get("incident_type", "") or ""))
    description = _fold_accents(str(facts.get("incident_description", "") or ""))
    has_collision = facts.get("has_collision")
    without_collision = facts.get("without_collision")
    missing_evidence = bool(facts.get("missing_evidence", False))
    has_contradictions = bool(facts.get("has_contradictions", False))
    repair_assessed = bool(facts.get("has_repair_estimate", False) or facts.get("repair_claimed", False))
    dates_valid = facts.get("policy_effective_dates_valid")
    damage_consistent = facts.get("damage_consistent")

    collision_phrase_negated = bool(
        _NEGATED_COLLISION_RE.search(incident_type)
        or _NEGATED_COLLISION_RE.search(description)
    )
    negated_collision = (
        without_collision is True
        or has_collision is False
        or (has_collision is not True and collision_phrase_negated)
    )
    collision_present = (
        has_collision is True
        or (
            has_collision is None
            and "collision" in incident_type
            and not _NEGATED_COLLISION_RE.search(incident_type)
            and without_collision is not True
            and not collision_phrase_negated
        )
    )
    mechanical_present = (
        "mechanical" in incident_type
        or "panne mecanique" in incident_type
        or "panne moteur" in incident_type
        or "engine failure" in description
        or "panne moteur" in description
        or "panne mecanique" in description
    )

    if cid == "C-01":
        if not collision_present:
            return (
                False,
                False,
                "C-01 governs collision damage; facts do not establish a collision incident.",
                (),
                ("collision incident",),
            )
        matched = ["collision incident"]
        missing: list[str] = []
        if dates_valid is True:
            matched.append("incident within policy effective dates")
        else:
            missing.append("incident within policy effective dates")
        if damage_consistent is True:
            matched.append("reported damage consistent with declared event")
        else:
            missing.append("reported damage consistent with declared event")

        if missing:
            return (
                True,
                False,
                "C-01 is applicable as the governing collision clause (citable), "
                f"but factual prerequisites are unmet or unverified: {', '.join(missing)}. "
                "Clause applicability does not establish coverage.",
                tuple(matched),
                tuple(missing),
            )
        return (
            True,
            True,
            "C-01 is applicable as the governing collision clause and evaluated prerequisites "
            "matched (coverage decision remains with decision.py).",
            tuple(matched),
            (),
        )

    if cid == "C-02":
        # Preserve the critical negation: 'without an insured collision'.
        if collision_present:
            return (
                False,
                False,
                "C-02 requires mechanical failure 'without an insured collision', "
                "which is negated because collision facts are present.",
                (),
                ("without an insured collision",),
            )
        if mechanical_present and negated_collision:
            return (
                True,
                True,
                "C-02 qualifiers matched: mechanical failure without an insured collision.",
                ("mechanical failure", "without an insured collision"),
                (),
            )
        return (
            False,
            False,
            "C-02 qualifiers not established (requires mechanical failure without collision).",
            (),
            ("mechanical failure", "without an insured collision"),
        )

    if cid == "C-03":
        if missing_evidence:
            return (
                True,
                True,
                "C-03 applies because required incident or damage evidence is missing.",
                ("missing required evidence",),
                (),
            )
        return (
            False,
            False,
            "C-03 not triggered because no missing evidence condition is indicated.",
            (),
            ("missing required evidence",),
        )

    if cid == "C-04":
        if has_contradictions:
            return (
                True,
                True,
                "C-04 applies because material contradictions between facts/documents are flagged.",
                ("material contradictions",),
                (),
            )
        return (
            False,
            False,
            "C-04 not triggered because no material contradictions are flagged.",
            (),
            ("material contradictions",),
        )

    if cid == "C-05":
        # Deductible clause is companion to an eligible collision/repair assessment,
        # not a mechanical exclusion where coverage does not apply.
        if mechanical_present and not collision_present:
            return (
                False,
                False,
                "C-05 deductible applies only when a covered claim is accepted, not to a C-02 exclusion.",
                (),
                ("covered collision assessment",),
            )
        if collision_present and repair_assessed and not missing_evidence:
            return (
                True,
                True,
                "C-05 applies as companion deductible rule for collision repair calculation.",
                ("collision repair assessment",),
                (),
            )
        return (
            False,
            False,
            "C-05 not yet applicable without both collision basis and repair estimate.",
            (),
            ("collision repair assessment",),
        )

    return (
        False,
        False,
        f"No deterministic applicability rule defined for clause {cid}.",
        (),
        (),
    )


def verify_clause_applicability(
    candidates: Sequence[ClauseCandidate],
    corpus: Sequence[ContractClause],
    facts: Mapping[str, Any],
    *,
    expected_contract_version: str,
    expected_contract_hash: str,
    include_full_corpus_fallback: bool = True,
) -> tuple[list[VerifiedClause], list[str]]:
    """Verify candidates verbatim against the expected contract version/hash and check qualifiers.

    Returns ``(verified_clauses, fallback_recovered_ids)``.
    """
    corpus_by_id: dict[str, ContractClause] = {}
    for clause in corpus:
        if clause.contract_version != expected_contract_version or clause.contract_hash != expected_contract_hash:
            raise ContractVersionMismatchError(
                f"Corpus clause {clause.clause_id} version/hash "
                f"({clause.contract_version}, {clause.contract_hash}) does not match expected "
                f"({expected_contract_version}, {expected_contract_hash})."
            )
        corpus_by_id[clause.clause_id] = clause

    verified: list[VerifiedClause] = []
    seen_ids: set[str] = set()

    for cand in candidates:
        c = cand.clause
        if c.contract_version != expected_contract_version or c.contract_hash != expected_contract_hash:
            raise ContractVersionMismatchError(
                f"Candidate clause {c.clause_id} version/hash "
                f"({c.contract_version}, {c.contract_hash}) does not match expected "
                f"({expected_contract_version}, {expected_contract_hash})."
            )
        canonical = corpus_by_id.get(c.clause_id)
        if canonical is None:
            raise ClauseVerificationError(
                f"Candidate clause '{c.clause_id}' does not exist in indexed contract corpus."
            )
        if c.title != canonical.title or c.body != canonical.body or c.source_anchor != canonical.source_anchor:
            raise ClauseVerificationError(
                f"Candidate clause '{c.clause_id}' text or source_anchor does not match verified corpus."
            )

        applicable, prereqs_ok, reason, matched_q, missing_q = _evaluate_clause_qualifiers(canonical, facts)
        verified.append(
            VerifiedClause(
                clause=canonical,
                applicable=applicable,
                verification_reason=reason,
                prerequisites_satisfied=prereqs_ok,
                matched_qualifiers=matched_q,
                missing_qualifiers=missing_q,
                retrieval_method=cand.retrieval_method,
                bm25_score=cand.bm25_score,
                query_ranks=dict(cand.query_ranks),
            )
        )
        seen_ids.add(canonical.clause_id)

    fallback_recovered_ids: list[str] = []
    if include_full_corpus_fallback:
        for clause in corpus:
            if clause.clause_id in seen_ids:
                continue
            applicable, prereqs_ok, reason, matched_q, missing_q = _evaluate_clause_qualifiers(clause, facts)
            if applicable:
                fallback_recovered_ids.append(clause.clause_id)
                verified.append(
                    VerifiedClause(
                        clause=clause,
                        applicable=True,
                        verification_reason=f"{reason} (recovered via full-corpus fallback)",
                        prerequisites_satisfied=prereqs_ok,
                        matched_qualifiers=matched_q,
                        missing_qualifiers=missing_q,
                        retrieval_method="full_scan_fallback",
                        bm25_score=None,
                        query_ranks={},
                    )
                )

    return verified, fallback_recovered_ids


def retrieve_and_verify(
    contract_path: Path,
    facts: Mapping[str, Any],
    *,
    queries: Sequence[RetrievalQuery | str] | None = None,
    contract_version: str = "synthetic-v1",
    top_k: int = 3,
    include_full_corpus_fallback: bool = True,
) -> RetrievalResult:
    """End-to-end deterministic contract retrieval + applicability verification helper."""
    clauses = parse_contract_clauses(contract_path, contract_version=contract_version)
    contract_hash = clauses[0].contract_hash

    executed_queries: list[RetrievalQuery] = []
    if queries is None:
        executed_queries = build_task_queries(facts)
    else:
        for idx, q in enumerate(queries):
            executed_queries.append(
                normalize_and_expand_query(q, name=f"query-{idx + 1}")
                if isinstance(q, str)
                else q
            )

    with ContractClauseIndex() as index:
        index.index_clauses(clauses)
        candidates = index.search_queries(
            executed_queries,
            contract_version=contract_version,
            contract_hash=contract_hash,
            top_k=top_k,
        )

    bm25_recall_ids = tuple(c.clause.clause_id for c in candidates)
    verified, fallback_ids = verify_clause_applicability(
        candidates,
        clauses,
        facts,
        expected_contract_version=contract_version,
        expected_contract_hash=contract_hash,
        include_full_corpus_fallback=include_full_corpus_fallback,
    )

    return RetrievalResult(
        contract_version=contract_version,
        contract_hash=contract_hash,
        queries_executed=tuple(executed_queries),
        candidates=tuple(candidates),
        verified_clauses=tuple(verified),
        fallback_recovered_ids=tuple(fallback_ids),
        bm25_recall_ids=bm25_recall_ids,
    )


def to_contract_evidence_item(
    verified_clause: VerifiedClause,
    *,
    claim_id: str | None = None,
) -> dict[str, Any]:
    """Convert a verified contract clause into an EvidenceStore-schema-compatible dict."""
    clause = verified_clause.clause
    if not _CLAUSE_ID_RE.match(clause.clause_id):
        raise ValueError(f"Invalid clause_id format: {clause.clause_id}")

    evidence_id = f"ev-contract-{clause.clause_id.lower()}"
    attributes: dict[str, Any] = {
        "field": "contract_clause",
        "clause_id": clause.clause_id,
        "title": clause.title,
        "contract_version": clause.contract_version,
        "contract_hash": clause.contract_hash,
        "applicable": verified_clause.applicable,
        "prerequisites_satisfied": verified_clause.prerequisites_satisfied,
        "matched_qualifiers": list(verified_clause.matched_qualifiers),
        "missing_qualifiers": list(verified_clause.missing_qualifiers),
        "verification_reason": verified_clause.verification_reason,
        "retrieval_method": verified_clause.retrieval_method,
        "quote": clause.body,
        "line_start": clause.line_start,
        "line_end": clause.line_end,
    }
    if claim_id is not None:
        attributes["claim_id"] = claim_id
    if verified_clause.bm25_score is not None:
        attributes["bm25_score"] = verified_clause.bm25_score

    return {
        "evidence_id": evidence_id,
        "source_type": "contract",
        "source_ref": clause.source_anchor,
        "claim": f"Clause {clause.clause_id} ({clause.title}): {clause.body}",
        "confidence": 1.0,
        "attributes": attributes,
    }
