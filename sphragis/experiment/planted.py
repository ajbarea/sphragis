"""Plant a convention of known strength, and find out whether the contrast can see it.

A null is ambiguous between no organizational house style and an instrument that cannot see
one. The positive control (an organization's adapter against the base model) shows adaptation
works; it does not show that RQ1's contrast, matched adapter against mismatched, can detect a
difference known to be there.

So one organization's corpus is split into two statistically identical halves, a mechanical
convention is imposed on a fraction of one half (or each half its own marker,
`symmetric_planted_corpora`), and the same contrast is run. Sweeping the fraction gives the
detection floor, and a null becomes a bound: any house style is weaker than a convention
applied to that share of refinements.

The convention must be mechanical, semantics-preserving, visible to the binding metric, and the
kind an organization enforces. Quote style, `plant`'s default, is all four: linters enforce it,
it changes the target text exactly where exact match reads, and it changes no behaviour.
"""

from __future__ import annotations

import io
import random
import re
import tokenize
from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from functools import cache
from typing import Any

from pygments.lexer import Lexer
from pygments.lexers.c_cpp import CppLexer
from pygments.lexers.dotnet import CSharpLexer
from pygments.lexers.javascript import JavascriptLexer
from pygments.lexers.jvm import JavaLexer
from pygments.lexers.php import PhpLexer
from pygments.token import Comment, Error, Keyword, Punctuation, String, Text, Whitespace

# A Python string literal with no escapes and no quote of the other kind inside it. Narrow
# on purpose: a transform that mangles a literal it half-understands would plant noise
# rather than a convention, and the point is that the planted signal is exactly known.
#
# The lookbehind is load-bearing. Without it the scan resumes inside an escaped literal and
# pairs the wrong quotes: `x = 'it\'s'` came out as `x = 'it\"s"`, which matches no convention,
# old or new. It also refuses a quote glued to a word character, which is how an apostrophe
# inside prose gets read as an opening delimiter.
SINGLE_QUOTED = re.compile(r"(?<![\\\w])'([^'\"\\\n]*)'")


def flip_quotes(text: str) -> str:
    """Single-quoted Python string literals become double-quoted. Semantics unchanged."""
    return SINGLE_QUOTED.sub(r'"\1"', text)


# The two halves of the symmetric quote-style plant (`PLANT_CONVENTIONS`). Literals are found by
# Python's own tokenizer, not a pattern: a pattern rewrites the quotes of a pair nested inside a
# literal of the other kind (`"Instance '%s'"`), and inside an f-string's braces it nests same-kind
# quotes, which is a syntax error before 3.12. Only a plain single-line literal whose text holds no
# quote or backslash is restyled; prefixed literals and anything inside an f- or t-string are left
# alone, and a fragment that does not tokenize is not restyled at all. `flip_quotes` keeps its
# pattern for the stored calibration.
_OPEN = {getattr(tokenize, n) for n in ("FSTRING_START", "TSTRING_START") if hasattr(tokenize, n)}
_CLOSE = {getattr(tokenize, n) for n in ("FSTRING_END", "TSTRING_END") if hasattr(tokenize, n)}


def _restyle(text: str, quote: str) -> str:
    """Every plain literal quoted the other way rewritten with `quote`, or the text unchanged."""
    other = "'" if quote == '"' else '"'
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError):
        return text
    # The tokenizer's rows are the lines readline gives, split on newlines alone; splitlines also
    # splits on form feeds and line separators, which would shift every later edit.
    offsets = [0]
    for line in io.StringIO(text).readlines():
        offsets.append(offsets[-1] + len(line))
    edits, depth = [], 0
    for token in tokens:
        if token.type in _OPEN:
            depth += 1
        elif token.type in _CLOSE:
            depth -= 1
        elif token.type == tokenize.STRING and depth == 0:
            literal = token.string
            inner = literal[1:-1]
            if (
                len(literal) >= 2
                and literal[0] == other == literal[-1]
                and not any(c in inner for c in "'\"\\\n")
            ):
                (row, col), (end_row, end_col) = token.start, token.end
                edits.append(
                    (offsets[row - 1] + col, offsets[end_row - 1] + end_col, quote + inner + quote)
                )
    for start, end, new in reversed(edits):
        text = text[:start] + new + text[end:]
    return text


def to_double(text: str) -> str:
    """Single-quoted plain literals become double-quoted: one half's quote style."""
    return _restyle(text, '"')


def to_single(text: str) -> str:
    """Double-quoted plain literals become single-quoted: the other half's quote style."""
    return _restyle(text, "'")


def is_python(row: Mapping[str, Any]) -> bool:
    """Quote style is a convention in Python; in PHP or shell the two quotes differ in meaning."""
    return str(row.get("path") or "").endswith(".py")


# The code-level plant in the other languages the organizations write (`PLANT_CONVENTIONS`'s
# `code`): quote style in PHP and JavaScript, where a literal holding no quote, backslash or newline
# (and in PHP no `$`, which a double-quoted string interpolates) means the same in either quote; and
# in C++, Java and C#, whose two quotes differ in meaning, the space a formatter puts or not between
# a control keyword and its parenthesis (clang-format `SpaceBeforeParens`). Tokens come from
# pygments, read with the code before the hunk (`context_before`), so a literal or keyword that
# pygments places inside a comment, another string, a template literal (outside an interpolation's
# code, `${}` in JavaScript and `{$}` in PHP) or a preprocessor line is not rewritten. A hunk
# pygments may be misreading is left whole, as the Python half leaves a fragment its tokenizer
# refuses: one where pygments reports an error, a string runs across a line or across the start of
# the hunk (a hunk that opens inside a comment holding an apostrophe reads so), a quote follows a
# letter, as an apostrophe in prose does, a block comment's `*` or `*/` reads as code, or the hunk
# holds what pygments does not read (`_UNREAD`). A hunk lying wholly inside a comment or string that
# opens above its context and closes below it may show none of these, and is then read as code.
@cache
def _lexer(language: str) -> Lexer:
    options = {"stripnl": False, "ensurenl": False}
    if language == "php":
        # A refinement is a fragment of a PHP file, never opened with `<?php`.
        return PhpLexer(startinline=True, **options)
    if language == "js":
        return JavascriptLexer(**options)
    if language == "java":
        return JavaLexer(**options)
    if language == "cs":
        return CSharpLexer(**options)
    return CppLexer(**options)


#: What pygments does not read in a language, so a hunk holding it is left whole: PHP 7.3's
#: heredoc closers (`JSON,`), which pygments takes for code, and a C++ raw string.
_UNREAD = {"php": ("<<<",), "cpp": ('R"',)}


def _lexed(text: str, language: str, context: str) -> tuple[list[tuple[int, Any, str]], int] | None:
    """The tokens of `context` and `text` read together, with where `text` starts in them; None
    where the reading may be wrong (above). Lexed with a final newline, since pygments closes a
    line comment only at one."""
    prefix = context if not context or context.endswith("\n") else context + "\n"
    source = prefix + text
    source += "" if source.endswith("\n") else "\n"
    offset = len(prefix)
    if any(mark in source for mark in _UNREAD.get(language, ())):
        return None
    tokens = list(_lexer(language).get_tokens_unprocessed(source))
    # An error anywhere, the context's too: a context cut inside a comment or a template literal
    # reads so, and its misreading runs on into the hunk.
    if any(kind in Error for _, kind, _ in tokens):
        return None
    for start, end in _string_spans(tokens):
        # One that opens in the context and runs into the hunk spans the newline joining them.
        if end > offset and "\n" in source[start : end - 1]:
            return None
        if end > offset and start > 0 and (source[start - 1].isalnum() or source[start - 1] == "_"):
            return None
    # A hunk line opening with `*`, or a `*/`, outside a comment token is a block comment the hunk
    # opened inside, whose words pygments would take for code.
    starts = [index for index, _, _ in tokens]

    def in_comment(at: int) -> bool:
        return tokens[max(bisect_right(starts, at) - 1, 0)][1] in Comment

    line = offset
    for text_line in text.split("\n"):
        stripped = text_line.lstrip()
        if stripped.startswith("*") and not in_comment(line + len(text_line) - len(stripped)):
            return None
        line += len(text_line) + 1
    closer = text.find("*/")
    while closer != -1:
        if not in_comment(offset + closer):
            return None
        closer = text.find("*/", closer + 2)
    return tokens, offset


def _string_spans(tokens: Sequence[tuple[int, Any, str]]) -> list[tuple[int, int]]:
    """Each literal as the run of string tokens pygments gives it."""
    spans: list[list[int]] = []
    for index, kind, value in tokens:
        if kind not in String:
            continue
        if spans and spans[-1][1] == index:
            spans[-1][1] = index + len(value)
        else:
            spans.append([index, index + len(value)])
    return [(start, end) for start, end in spans]


_UNSAFE = {"php": "'\"\\\n$", "js": "'\"\\\n"}


def _restyle_lexed(text: str, quote: str, language: str, context: str = "") -> str:
    """Every plain `language` literal in `text` quoted the other way rewritten with `quote`. An
    interpolation brings a `$`, an escape a backslash, and a template or heredoc opens with no
    quote, so none is plain."""
    lexed = _lexed(text, language, context)
    if lexed is None:
        return text
    tokens, offset = lexed
    other = "'" if quote == '"' else '"'
    source = "".join(value for _, _, value in tokens)
    for start, end in reversed(_string_spans(tokens)):
        if start < offset or end > offset + len(text):
            continue
        literal = source[start:end]
        inner = literal[1:-1]
        if (
            len(literal) >= 2
            and literal[0] == other == literal[-1]
            and not any(c in inner for c in _UNSAFE[language])
        ):
            at = start - offset
            text = text[:at] + quote + inner + quote + text[at + len(literal) :]
    return text


#: The control statements whose parenthesis a C-family formatter spaces or not.
CONTROL_KEYWORDS = frozenset({"if", "for", "while", "switch"})


def _space_control(text: str, space: str, language: str = "cpp", context: str = "") -> str:
    """Every control keyword in `text` followed on its line by `(`, with `space` between them."""
    lexed = _lexed(text, language, context)
    if lexed is None:
        return text
    tokens, offset = lexed
    edits = []
    for i, (index, kind, value) in enumerate(tokens):
        if index < offset or kind not in Keyword or value not in CONTROL_KEYWORDS:
            continue
        j = i + 1
        while j < len(tokens) and tokens[j][1] in (Text, Whitespace) and not tokens[j][2].strip():
            j += 1
        start, end = index + len(value) - offset, (tokens[j][0] - offset if j < len(tokens) else 0)
        if (
            j < len(tokens)
            and tokens[j][1] in Punctuation
            and tokens[j][2].startswith("(")
            and end <= len(text)
            and "\n" not in text[start:end]
            and text[start:end] != space
        ):
            edits.append((start, end))
    for start, end in reversed(edits):
        text = text[:start] + space + text[end:]
    return text


def php_single(text: str, context: str = "") -> str:
    return _restyle_lexed(text, "'", "php", context)


def php_double(text: str, context: str = "") -> str:
    return _restyle_lexed(text, '"', "php", context)


def js_single(text: str, context: str = "") -> str:
    return _restyle_lexed(text, "'", "js", context)


def js_double(text: str, context: str = "") -> str:
    return _restyle_lexed(text, '"', "js", context)


def _spaced(language: str) -> Callable[[str, str], str]:
    def spaced(text: str, context: str = "") -> str:
        """`if (`: Qt's own style (Qt Coding Style), clang-format's `ControlStatements`."""
        return _space_control(text, " ", language, context)

    return spaced


def _tight(language: str) -> Callable[[str, str], str]:
    def tight(text: str, context: str = "") -> str:
        """`if(`: clang-format's `Never`."""
        return _space_control(text, "", language, context)

    return tight


cpp_spaced, cpp_tight = _spaced("cpp"), _tight("cpp")


#: The files each language's half of the code-level plant reads, by suffix. A `.ts` is TypeScript
#: in some organizations and a Qt translation file in Qt, so it is read as neither.
_SUFFIXES = {
    "py": (".py",),
    "php": (".php",),
    "js": (".js", ".mjs", ".cjs"),
    "cpp": (".cpp", ".cc", ".cxx", ".h", ".hh", ".hpp", ".hxx"),
    "java": (".java",),
    "cs": (".cs",),
}
#: Each half's code-level convention, by language: half a single quotes and `if (`, half b double
#: quotes and `if(`. Python's pair is the quote-style plant δ's exchange rate was read on, and it
#: reads no context, as δ's did.
_CODE_HALVES: tuple[dict[str, Callable[..., str]], dict[str, Callable[..., str]]] = (
    {
        "py": to_single,
        "php": php_single,
        "js": js_single,
        **{lang: _spaced(lang) for lang in ("cpp", "java", "cs")},
    },
    {
        "py": to_double,
        "php": php_double,
        "js": js_double,
        **{lang: _tight(lang) for lang in ("cpp", "java", "cs")},
    },
)


def language_of(row: Mapping[str, Any]) -> str | None:
    """The language the code-level plant reads `row` as, from its path, or None."""
    path = str(row.get("path") or "")
    return next((lang for lang, ends in _SUFFIXES.items() if path.endswith(ends)), None)


def _by_language(half: Mapping[str, Callable[..., str]]) -> Callable[[str, Mapping], str]:
    def transform(text: str, row: Mapping[str, Any]) -> str:
        language = language_of(row)
        if language is None:
            return text
        if language == "py":
            return half[language](text)
        return half[language](text, str(row.get("context_before") or ""))

    return transform


code_a = _by_language(_CODE_HALVES[0])
code_b = _by_language(_CODE_HALVES[1])


MARKER = "  # reviewed"
# The other half's convention in the symmetric design. Same shape and length as MARKER so the
# two are equally easy to learn and neither side is handed the simpler rule.
MARKER_OTHER = "  # approved"


def _append(text: str, marker: str) -> str:
    if not text or text.rstrip().endswith(marker.strip()):
        return text
    return text.rstrip("\n") + marker


def append_marker_other(text: str) -> str:
    """The second half's annotation in the symmetric design; see `symmetric_planted_corpora`."""
    return _append(text, MARKER_OTHER)


def append_marker(text: str) -> str:
    """Append a fixed annotation to the refinement's last line.

    The ceiling case, and deliberately artificial. Quote style is realistic but eligible on
    only 14.8% of OpenStack's refinements and 1.7% of Qt's, so a sweep over it cannot reach
    a strong enough signal to find where detection fails. This applies to every refinement
    and is the easiest thing a model could learn, so the contrast failing to see it would
    mean the contrast cannot see anything. Reported as a ceiling, never as a realistic
    organizational convention.
    """
    return _append(text, MARKER)


def would_change(text: str, transform: Callable[[str], str] = flip_quotes) -> bool:
    return transform(text) != text


def halves(
    rows: Sequence[Mapping[str, Any]], *, seed: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split into two halves by change, so no change contributes to both sides.

    Splitting by example would put a change's own refinements on both sides, and the halves
    would share vocabulary for a reason that has nothing to do with the planted convention.
    """
    by_change: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_change.setdefault(str(row["change_id"]), []).append(dict(row))
    ids = sorted(by_change)
    rng = random.Random(seed)
    rng.shuffle(ids)
    cut = len(ids) // 2
    left = [row for cid in ids[:cut] for row in by_change[cid]]
    right = [row for cid in ids[cut:] for row in by_change[cid]]
    return left, right


def plant(
    rows: Sequence[Mapping[str, Any]],
    *,
    fraction: float,
    seed: int,
    field: str = "after",
    transform: Callable[[str], str] = flip_quotes,
    applies: Callable[[Mapping[str, Any]], bool] | None = None,
    record_ids: bool = False,
    by_row: Callable[[str, Mapping[str, Any]], str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Impose the convention on a fraction of rows, and report what was actually imposed.

    The realised rate is not the nominal one and must never be reported as if it were. The
    transform is a no-op on a refinement containing no single-quoted literal, so asking for
    half and getting a fifth is the normal case. Every number this calibration produces is
    indexed by the realised rate. A row `applies` refuses is never eligible. With `record_ids`, the
    ids of the rows changed are reported, so a reader can take the planted examples apart.
    `by_row`, given, replaces `transform` with one that reads the row too (the code-level plant
    reads its language from the row's path).
    """
    if not 0.0 <= fraction <= 1.0:
        raise ValueError(f"fraction must lie in [0, 1], got {fraction}")
    rng = random.Random(seed)
    out: list[dict[str, Any]] = []
    eligible = changed = 0
    changed_ids: list[str] = []
    for row in rows:
        copy = dict(row)
        text = str(copy.get(field, ""))
        if applies is not None and not applies(row):
            new = text
        else:
            new = by_row(text, row) if by_row is not None else transform(text)
        if new != text:
            eligible += 1
            if rng.random() < fraction:
                copy[field] = new
                changed += 1
                changed_ids.append(str(row.get("id")))
        out.append(copy)
    total = len(out)
    return out, {
        "nominal_fraction": fraction,
        "examples": float(total),
        "eligible": float(eligible),
        "changed": float(changed),
        "realised_fraction": changed / total if total else 0.0,
        "realised_of_eligible": changed / eligible if eligible else 0.0,
        **({"changed_ids": changed_ids} if record_ids else {}),
    }


def planted_corpora(
    rows: Sequence[Mapping[str, Any]],
    *,
    fraction: float,
    seed: int,
    field: str = "after",
    transform: Callable[[str], str] = flip_quotes,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, float]]:
    """Two halves of one corpus, the convention imposed on the second only.

    The first half is returned untouched rather than given a complementary convention, so
    the contrast measures one planted difference and not two.
    """
    left, right = halves(rows, seed=seed)
    planted_right, report = plant(
        right, fraction=fraction, seed=seed + 1, field=field, transform=transform
    )
    return left, planted_right, report


def symmetric_planted_corpora(
    rows: Sequence[Mapping[str, Any]],
    *,
    fraction: float,
    seed: int,
    field: str = "after",
    transform_a: Callable[[str], str] = append_marker_other,
    transform_b: Callable[[str], str] = append_marker,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, float]]]:
    """Two halves, each carrying its OWN convention at the same rate.

    The asymmetric design leaves one half convention-free, and that is not what two
    organizations look like: each has its own habits. It also produced the result this exists
    to test. At a quarter, the planted adapter over-applied its convention and lost on its own
    half, because the unplanted adapter never added anything and so matched every reference
    that lacked the annotation. With a convention on both sides, neither adapter has that
    free win, and whether the matched adapter now wins on both sides is the question the
    gate actually asks of two organizations.
    """
    left, right = halves(rows, seed=seed)
    planted_left, report_a = plant(
        left, fraction=fraction, seed=seed + 2, field=field, transform=transform_a
    )
    planted_right, report_b = plant(
        right, fraction=fraction, seed=seed + 1, field=field, transform=transform_b
    )
    return planted_left, planted_right, {"a": report_a, "b": report_b}


#: Each convention the symmetric plant can impose: the two halves' transforms, in side order,
#: and which rows it may touch. `quotes` is the code-level convention the exchange rate between
#: exact match and s is read on (review panel item 15), on Python rows; `code` is check 5 on
#: OpenStack and Wikimedia (registered 2026-11-16, `cells.registered_plant`) and on Apache
#: (2026-12-26), the same quote styles on Python, PHP and JavaScript rows with the control-keyword
#: spacing standing in on C++, Java and C# rows, so on Python rows the instrument that shows
#: detection is the one δ's rate was read on. `marker`, each half's end-of-line marker, was every
#: organization's check 5 before, stays Qt's (2026-11-17) and is .NET's (2026-12-26).
PLANT_CONVENTIONS: dict[
    str,
    tuple[
        tuple[Callable[..., str], Callable[..., str]],
        Callable[[Mapping[str, Any]], bool] | None,
    ],
] = {
    "marker": ((append_marker_other, append_marker), None),
    "quotes": ((to_single, to_double), is_python),
    "code": ((code_a, code_b), None),
}
#: The conventions whose transforms read the row as well as its text (`plant`'s `by_row`).
ROW_CONVENTIONS = frozenset({"code"})
