"""Locate an evidence quote inside a clinical note.

Purpose: turn a verbatim quote returned by an engine into character offsets
the frontend can highlight. This is the first guardrail in MedNav: a quote that
cannot be found is reported as ungrounded rather than trusted.

Inputs: the note text and a quote string.
Outputs: (start, end) as Unicode code-point offsets, end exclusive, or None.
Dependents: agent.tools (fact quotes).

Matching strategy, in order. Note and quote are first normalized character
for character (Unicode dashes and minus to "-", curly quotes to straight ones,
non-breaking and other Unicode spaces to " "), so offsets stay valid.
1. Exact substring.
2. Whitespace-insensitive: any whitespace run in the quote matches any
   whitespace run in the note (models often normalise newlines and doubled
   spaces).
3. Case-insensitive on top of 2.
4. Punctuation-insensitive: the quote's words (letters and digits) must appear
   in the note in order, separated only by spaces or punctuation ("T8 T10"
   finds "T8-T10", "9 mm" finds "9-mm").
5. Elided quotes ("A ... B", with "..." or "…"): every piece is located in
   order by rules 1-4, each at least MIN_PIECE characters, and the whole
   stretch no longer than MAX_ELIDED_SPAN; the span runs from the first piece
   to the last. Models elide when one fact is stated across two sentences.
6. Joined sentences: a quote with no "..." that is not found is split after
   sentence punctuation (. ; :) and the pieces are located by the rules of 5.
   Smaller models join non-adjacent sentences without marking the gap.
7. Near-verbatim: a quote of at least MIN_FUZZY_WORDS words matches a stretch
   of the note whose word sequence agrees with it at a ratio of at least
   FUZZY_RATIO (difflib), allowing a changed, dropped or added word. The text
   must still be in the note; paraphrase does not pass.

Python string indices are code points, so offsets are already what the
frontend's segmenter expects.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher


MIN_PIECE = 10
MAX_ELIDED_SPAN = 600
MIN_FUZZY_WORDS = 6
FUZZY_RATIO = 0.9
_ELLIPSIS = re.compile(r"\s*(?:\.\.\.|…)\s*")
_SENTENCE_GAP = re.compile(r"(?<=[.;:])\s+")
_WORD = re.compile(r"[A-Za-z0-9]+")
_NORMALIZE = str.maketrans({
    **{c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u00ad"},
    **{c: "'" for c in "\u2018\u2019\u201a\u2032"},
    **{c: '"' for c in "\u201c\u201d\u201e\u2033"},
    **{c: " " for c in "\u00a0\u2007\u2009\u200a\u202f\u3000"},
})


def _normalize(text: str) -> str:
    """Same length as the input, so offsets found in the result are offsets in the original."""
    return text.translate(_NORMALIZE)


def _loose_pattern(quote: str) -> str:
    tokens = quote.split()
    return r"\s+".join(re.escape(t) for t in tokens)


def _word_pattern(quote: str) -> re.Pattern | None:
    words = _WORD.findall(quote)
    if not words:
        return None
    return re.compile(r"[\W_]*".join(re.escape(w) for w in words), re.IGNORECASE)


def _locate_from(note: str, quote: str, offset: int) -> tuple[int, int] | None:
    index = note.find(quote, offset)
    if index != -1:
        return index, index + len(quote)
    pattern = _loose_pattern(quote)
    for flags in (0, re.IGNORECASE):
        match = re.compile(pattern, flags).search(note, offset)
        if match:
            return match.start(), match.end()
    words = _word_pattern(quote)
    match = words.search(note, offset) if words else None
    return (match.start(), match.end()) if match else None


def _locate_pieces(note: str, quote: str, splitter: re.Pattern) -> tuple[int, int] | None:
    pieces = [p.strip() for p in splitter.split(quote) if p.strip()]
    if len(pieces) < 2 or any(len(p) < MIN_PIECE for p in pieces):
        return None
    first = _locate_from(note, pieces[0], 0)
    if first is None:
        return None
    end = first[1]
    for piece in pieces[1:]:
        span = _locate_from(note, piece, end)
        if span is None:
            return None
        end = span[1]
    return (first[0], end) if end - first[0] <= MAX_ELIDED_SPAN else None


def _locate_fuzzy(note: str, quote: str) -> tuple[int, int] | None:
    q = [w.lower() for w in _WORD.findall(quote)]
    if len(q) < MIN_FUZZY_WORDS:
        return None
    spans = [(m.start(), m.end(), m.group().lower()) for m in _WORD.finditer(note)]
    words = [w for _, _, w in spans]
    best, best_span = 0.0, None
    for size in {len(q) - 1, len(q), len(q) + 1}:
        for i in range(0, max(len(words) - size + 1, 0)):
            window = words[i:i + size]
            if window[0] != q[0] and window[-1] != q[-1]:
                continue  # an anchored word at either end keeps the scan cheap and the match local
            ratio = SequenceMatcher(None, q, window, autojunk=False).ratio()
            if ratio > best:
                best, best_span = ratio, (spans[i][0], spans[i + size - 1][1])
    return best_span if best >= FUZZY_RATIO else None


def locate(note: str, quote: str) -> tuple[int, int] | None:
    """Return the span of `quote` inside `note`, or None when it is not there."""
    if not quote or not quote.strip():
        return None
    note, quote = _normalize(note), _normalize(quote)

    index = note.find(quote)
    if index != -1:
        return index, index + len(quote)

    span = _locate_from(note, quote, 0)
    if span is not None:
        return span
    span = _locate_pieces(note, quote, _ELLIPSIS if _ELLIPSIS.search(quote) else _SENTENCE_GAP)
    if span is not None:
        return span
    return _locate_fuzzy(note, quote)


