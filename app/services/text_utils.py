import re

from app.regexes import (
    BACKSPACE_CMD_RE,
    CARRIAGE_RETURN_CMD_RE,
    ESCAPED_NEWLINE_RE,
    FIG_ALIAS_RE,
    FORM_FEED_CMD_RE,
    INLINE_OR_DISPLAY_MATH_RE,
    LATEX_N_CMD_RE,
    LATEX_T_ANY_RE,
    LATEX_T_GLOBAL_RE,
    MD_ANY_IMAGE_RE,
    UNICODE_ESCAPE_RE,
)


def _decode_unicode_escape(match: re.Match[str]) -> str:
    cp = int(match.group(1), 16)
    if cp < 0x20 or 0xD800 <= cp <= 0xDFFF:
        return match.group(0)
    return chr(cp)


def _repair_math_span(match: re.Match[str]) -> str:
    span = match.group(0)
    span = LATEX_T_ANY_RE.sub(r"\\t", span)
    span = LATEX_N_CMD_RE.sub(r"\\n", span)
    return span


def repair_latex_control_chars(text: str | None) -> str:
    """Repair ASCII control characters and literal escapes caused by unescaped/double-escaped JSON strings."""
    if not text:
        return "" if text is None else text

    cleaned = text.replace("\x00", "").replace("\r\n", "\n")

    # Decode literal JSON \uXXXX escapes (e.g. \u20b9 -> ₹) before KaTeX/ziamath sees \u as a breve accent.
    cleaned = UNICODE_ESCAPE_RE.sub(_decode_unicode_escape, cleaned)

    # Convert literal double-escaped \n (e.g. \nFour, \nA.) into real newlines while preserving LaTeX \nu, \neq, etc.
    cleaned = ESCAPED_NEWLINE_RE.sub("\n", cleaned)

    # \f (\x0c) -> \frac, \forall, etc.
    cleaned = FORM_FEED_CMD_RE.sub(r"\\f", cleaned).replace("\x0c", "")

    # \b (\x08) -> \beta, \binom, \begin, \bar, etc.
    cleaned = BACKSPACE_CMD_RE.sub(r"\\b", cleaned).replace("\x08", "")

    # Standalone \r (\x0d) -> \r{l}ambda (model quirk) or \rho, \right, etc.
    cleaned = cleaned.replace("\r{l}ambda", r"\lambda")
    cleaned = CARRIAGE_RETURN_CMD_RE.sub(r"\\r", cleaned).replace("\r", " ")

    # Known \t commands globally (in case math delimiters were missing/broken)
    cleaned = LATEX_T_GLOBAL_RE.sub(r"\\t", cleaned)

    # Inside math spans, repair both \t<cmd> and \n<cmd> (e.g., \times, \theta, \nu, \neq)
    cleaned = INLINE_OR_DISPLAY_MATH_RE.sub(_repair_math_span, cleaned)
    return cleaned


def alias_markdown_images(text: str) -> tuple[str, dict[str, tuple[str, str]]]:
    """Replace long Markdown image URLs with short FIG_k tokens to prevent LLM omission/truncation."""
    url_to_alias: dict[str, str] = {}
    aliases: dict[str, tuple[str, str]] = {}

    def _sub(match: re.Match[str]) -> str:
        alt, url = match.group(1), match.group(2)
        alias = url_to_alias.get(url)
        if alias is None:
            alias = f"FIG_{len(aliases) + 1}"
            url_to_alias[url] = alias
            aliases[alias] = (alt, url)
        return f"![{alt}]({alias})"

    return MD_ANY_IMAGE_RE.sub(_sub, text), aliases


def restore_markdown_images(
    text: str,
    aliases: dict[str, tuple[str, str]],
) -> str:
    """Restore FIG_k aliases back into full verbatim ![caption](url) Markdown images."""
    if not text or not aliases:
        return text

    def _sub_wrapped(match: re.Match[str]) -> str:
        alt, target = match.group(1), match.group(2)
        entry = aliases.get(target)
        if entry is None:
            return match.group(0)
        orig_alt, real_url = entry
        chosen_alt = alt.strip() or orig_alt
        return f"![{chosen_alt}]({real_url})"

    restored = MD_ANY_IMAGE_RE.sub(_sub_wrapped, text)

    def _sub_bare(match: re.Match[str]) -> str:
        key = match.group(1) or match.group(2)
        entry = aliases.get(key)
        if entry is None:
            return match.group(0)
        orig_alt, real_url = entry
        return f"![{orig_alt}]({real_url})"

    return FIG_ALIAS_RE.sub(_sub_bare, restored)
