#!/usr/bin/env python3
"""Compare a session transcript against the session-log decision trail.

Read-only and deterministic. Given a normalized session transcript (the
collect-transcripts event schema) and the ``Decisions`` bullets parsed from
``session-log.md``, report:

* ``missing-from-trail`` — a decision stated in the transcript that no
  session-log decision records. Its evidence is the ``transcript:<event-id>``
  pointer of the event that stated it.
* ``missing-from-transcript`` — a session-log decision that nothing in the
  transcript discusses. It carries the ``session_log_ref`` instead of a
  transcript pointer, because there is no event to point at.

Transcripts are read in one of two ways:

* a JSONL file of already-normalized events (``--transcript``), read as plain
  dicts so this module needs nothing from collect-transcripts; or
* a raw harness session (``--transcript-harness`` + ``--transcript-session``),
  normalized through the collect-transcripts adapter for that harness. The
  adapter package is imported lazily, only on this path.

All transcript text is passed through session-log's sanitizer before it is
matched or quoted, so a finding never carries a secret into the ledger.

Decision extraction is a marker match over assistant text ("Decision:",
"decided to", "going with", "chose", "opted", "settled on", …). It is
deliberately simple: it finds explicit statements of choice, which is what
the session-log is meant to record, and leaves judgement to the auditor.
"""
from __future__ import annotations

import importlib
import importlib.util
import inspect
import json
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
_SKILLS_ROOT = _THIS_DIR.parents[1]
_COLLECT_TRANSCRIPTS_SCRIPTS = _SKILLS_ROOT / "collect-transcripts" / "scripts"
_SANITIZER_PATH = _SKILLS_ROOT / "session-log" / "scripts" / "sanitize_session_log.py"

# Explicit statements of a choice. Matched case-insensitively per sentence.
DECISION_MARKERS = re.compile(
    r"\b(?:decision\s*:|decided\s+(?:to|on|that)|i'?ll\s+go\s+with|going\s+with|"
    r"chose|choosing|opted\s+(?:to|for)|settled\s+on|we'?ll\s+use)",
    re.IGNORECASE,
)

# Words that carry no topic: the markers themselves plus filler. Removed
# before comparing a transcript sentence with a session-log decision.
_STOPWORDS = frozenset(
    {
        "decision", "decided", "going", "with", "chose", "choose", "choosing",
        "opted", "settled", "that", "this", "these", "those", "then", "than",
        "will", "would", "should", "because", "instead", "rather", "from",
        "into", "over", "just", "also", "here", "there", "which", "what",
        "when", "where", "while", "about", "after", "before", "only", "keep",
        "make", "made", "have", "been", "being", "were", "they", "them",
        "their", "it's", "let's", "use", "using",
    }
)
_WORD_RE = re.compile(r"[a-z0-9]+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")

MATCH_THRESHOLD = 0.5
_MAX_DECISION_CHARS = 240


class TranscriptError(Exception):
    """The transcript could not be read or normalized."""


# ─────────────────────────────────────────────────────────────────────────
# Loading
# ─────────────────────────────────────────────────────────────────────────


@dataclass
class Transcript:
    events: list[dict[str, Any]] = field(default_factory=list)
    harness: str | None = None
    session_id: str | None = None
    model: str | None = None

    @property
    def event_ids(self) -> set[str]:
        return {str(e["event_id"]) for e in self.events if e.get("event_id")}

    def info(self) -> dict[str, Any]:
        out: dict[str, Any] = {"event_count": len(self.events)}
        if self.harness:
            out["harness"] = self.harness
        if self.session_id:
            out["session_id"] = self.session_id
        return out


def _from_events(events: list[dict[str, Any]]) -> Transcript:
    harness = next((e.get("harness") for e in events if e.get("harness")), None)
    session_id = next((e.get("session_id") for e in events if e.get("session_id")), None)
    model = next(
        (e.get("model") for e in events if e.get("role") == "assistant" and e.get("model")),
        None,
    )
    return Transcript(events=events, harness=harness, session_id=session_id, model=model)


def load_normalized_jsonl(path: Path) -> Transcript:
    """Read a JSONL file of normalized events (collect-transcripts schema)."""
    try:
        text = Path(path).read_text()
    except OSError as exc:
        raise TranscriptError(f"cannot read transcript {path}: {exc}") from exc
    events: list[dict[str, Any]] = []
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise TranscriptError(f"{path}:{n} is not JSON: {exc}") from exc
        if not isinstance(event, dict) or not event.get("event_id"):
            raise TranscriptError(f"{path}:{n} is not a normalized event (no event_id)")
        events.append(event)
    return _from_events(events)


def load_harness_session(
    harness: str, session_id: str, *, base_dir: str | None = None
) -> Transcript:
    """Normalize a raw harness session through its collect-transcripts adapter."""
    if not re.fullmatch(r"[a-z0-9_]+", harness or ""):
        raise TranscriptError(f"invalid harness name {harness!r}")
    scripts = str(_COLLECT_TRANSCRIPTS_SCRIPTS)
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    try:
        base = importlib.import_module("adapters.base")
        module = importlib.import_module(f"adapters.{harness}")
    except ImportError as exc:
        raise TranscriptError(f"no collect-transcripts adapter for harness {harness!r}") from exc
    adapter_cls = next(
        (
            cls
            for _, cls in inspect.getmembers(module, inspect.isclass)
            if issubclass(cls, base.AdapterBase) and getattr(cls, "HARNESS_ID", None) == harness
        ),
        None,
    )
    if adapter_cls is None:
        raise TranscriptError(f"adapter module for {harness!r} defines no adapter class")
    try:
        adapter = adapter_cls(base_dir=base_dir) if base_dir else adapter_cls()
        normalized = adapter.normalize_session(session_id)
    except Exception as exc:  # adapters raise AdapterError, OSError, ValueError…
        raise TranscriptError(f"{harness} session {session_id!r}: {exc}") from exc
    if not normalized:
        # Adapters log and return [] for a missing or unreadable session rather
        # than raising; an empty transcript would make every recorded decision
        # look missing-from-transcript.
        raise TranscriptError(
            f"{harness} session {session_id!r} produced no events (missing or unreadable)"
        )
    transcript = _from_events([event.to_dict() for event in normalized])
    transcript.harness = transcript.harness or harness
    transcript.session_id = transcript.session_id or session_id
    return transcript


# ─────────────────────────────────────────────────────────────────────────
# Sanitizing and extraction
# ─────────────────────────────────────────────────────────────────────────

_sanitize_fn: Any = None


def _sanitize(text: str) -> str:
    """Redact secrets with session-log's sanitizer (loaded by path, once)."""
    global _sanitize_fn
    if _sanitize_fn is None:
        name = "_sanitize_session_log_for_audit_choices"
        spec = importlib.util.spec_from_file_location(name, _SANITIZER_PATH)
        if spec is None or spec.loader is None:  # pragma: no cover - defensive
            raise ImportError(f"cannot load {_SANITIZER_PATH}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        _sanitize_fn = module.sanitize
    return _sanitize_fn(text)[0]


def _text_blocks(event: dict[str, Any]) -> Iterable[str]:
    content = event.get("content")
    if isinstance(content, str):
        yield content
        return
    for block in content or []:
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
            yield str(block["text"])


def _clean_sentence(sentence: str) -> str:
    sentence = re.sub(r"^[\s>*#\-–•\d.)]+", "", sentence).strip()
    sentence = sentence.replace("**", "").replace("`", "")
    if len(sentence) > _MAX_DECISION_CHARS:
        sentence = sentence[: _MAX_DECISION_CHARS - 1].rstrip() + "…"
    return sentence


def extract_decisions(transcript: Transcript) -> list[dict[str, str]]:
    """Return ``[{event_id, text}]`` for each explicit decision in assistant text."""
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for event in transcript.events:
        if event.get("role") != "assistant" or not event.get("event_id"):
            continue
        for block in _text_blocks(event):
            for sentence in _SENTENCE_SPLIT.split(_sanitize(block)):
                if not DECISION_MARKERS.search(sentence):
                    continue
                text = _clean_sentence(sentence)
                key = (str(event["event_id"]), text)
                if text and key not in seen and topic_keywords(text):
                    seen.add(key)
                    out.append({"event_id": str(event["event_id"]), "text": text})
    return out


def topic_keywords(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(text.lower()) if len(w) > 3 and w not in _STOPWORDS}


def _similar(a: set[str], b: set[str], threshold: float = MATCH_THRESHOLD) -> bool:
    if not a or not b:
        return False
    return len(a & b) / min(len(a), len(b)) >= threshold


# ─────────────────────────────────────────────────────────────────────────
# Comparison
# ─────────────────────────────────────────────────────────────────────────


def compare_trail(
    transcript: Transcript, known_decisions: list[dict[str, str]]
) -> list[dict[str, Any]]:
    """Return trail findings (schema ``$defs/trail_finding``) for one transcript."""
    findings: list[dict[str, Any]] = []
    trail = [
        (d, topic_keywords(f"{d.get('title', '')} {d.get('rationale', '')}"))
        for d in known_decisions
    ]
    for decision in extract_decisions(transcript):
        words = topic_keywords(decision["text"])
        if not any(_similar(words, trail_words) for _, trail_words in trail):
            findings.append(
                {
                    "kind": "missing-from-trail",
                    "decision": decision["text"],
                    "evidence": [f"transcript:{decision['event_id']}"],
                }
            )

    # A trail decision counts as discussed when any transcript text (either
    # role, any text block) covers it, not only marker sentences: the
    # session may have reasoned to it without saying "decided".
    discussed = [
        topic_keywords(_sanitize(block))
        for event in transcript.events
        if event.get("role") in ("assistant", "user")
        for block in _text_blocks(event)
    ]
    for d, trail_words in trail:
        if not any(_similar(trail_words, words) for words in discussed):
            finding: dict[str, Any] = {
                "kind": "missing-from-transcript",
                "decision": _clean_sentence(d.get("title", "")) or "(untitled decision)",
                "evidence": [],
            }
            if d.get("ref"):
                finding["session_log_ref"] = d["ref"]
            findings.append(finding)
    return findings


def load_from_args(
    *,
    path: str | Path | None = None,
    harness: str | None = None,
    session_id: str | None = None,
    base_dir: str | None = None,
) -> Transcript | None:
    """Load whichever transcript source was given; ``None`` when none was.

    Raises :class:`TranscriptError` when a source was given but cannot be
    read, or when ``harness`` and ``session_id`` are not given together.
    """
    if path:
        return load_normalized_jsonl(Path(path))
    if harness or session_id:
        if not (harness and session_id):
            raise TranscriptError("--transcript-harness and --transcript-session go together")
        return load_harness_session(harness, session_id, base_dir=base_dir)
    return None
