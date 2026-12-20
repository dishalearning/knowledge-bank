import re

from app.regexes import (
    BACKSPACE_CMD_RE,
    CARRIAGE_RETURN_CMD_RE,
    FORM_FEED_CMD_RE,
    INLINE_OR_DISPLAY_MATH_RE,
    LATEX_N_CMD_RE,
    LATEX_T_ANY_RE,
    LATEX_T_GLOBAL_RE,
)


def _repair_math_span(match: re.Match[str]) -> str:
    span = match.group(0)
    span = LATEX_T_ANY_RE.sub(r"\\t", span)
    span = LATEX_N_CMD_RE.sub(r"\\n", span)
    return span


def repair_latex_control_chars(text: str | None) -> str:
    """Repair ASCII control characters caused by unescaped LaTeX backslashes in JSON."""
    if not text:
        return "" if text is None else text

    cleaned = text.replace("\x00", "").replace("\r\n", "\n")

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
