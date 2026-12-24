"""Centralized compiled regular expressions used across the application and eval suite."""

import re

# ---------------------------------------------------------------------------
# PDF parsing & figures
# ---------------------------------------------------------------------------

FIGURE_CAPTION_RE = re.compile(r"^(?:Fig(?:ure)?|Table)\.?\s+\d+", re.IGNORECASE)
FIGURE_PLACEHOLDER_RE = re.compile(r"\[\[FIGURE:[^\]]+\]\]")


def figure_placeholder_line_re(placeholder: str) -> re.Pattern[str]:
    """Match a figure placeholder occurring on its own standalone line."""
    return re.compile(rf"(?m)^[ \t]*{re.escape(placeholder)}[ \t]*$")


# ---------------------------------------------------------------------------
# LaTeX control-character repair
# ---------------------------------------------------------------------------

LATEX_N_CMD_PATTERN = (
    r"(?:u|eq|eg|e|abla|otin|olimits|i|ot|sim|mid|parallel|cong|less|gtr|leq|geq|"
    r"vdash|vDash|leftarrow|rightarrow|Leftarrow|Rightarrow|leftrightarrow|"
    r"Leftrightarrow|atural|ewline)(?![A-Za-z])"
)
LATEX_N_CMD_RE = re.compile(r"\n(?=" + LATEX_N_CMD_PATTERN + r")")
ESCAPED_NEWLINE_RE = re.compile(r"\\n(?!" + LATEX_N_CMD_PATTERN + r")")
UNICODE_ESCAPE_RE = re.compile(r"\\u([0-9a-fA-F]{4})")
LATEX_T_GLOBAL_RE = re.compile(
    r"\t(?=(?:ext|imes|heta|au|frac|riangle|herefore|extstyle)(?![A-Za-z]))"
)
LATEX_T_ANY_RE = re.compile(r"\t(?=[A-Za-z])")
INLINE_OR_DISPLAY_MATH_RE = re.compile(
    r"\$\$[\s\S]+?\$\$|"
    r"\\\[[\s\S]+?\\\]|"
    r"\\\([\s\S]+?\\\)|"
    r"\$(?:[^\n$]|" + r"\n(?=" + LATEX_N_CMD_PATTERN + r"))+?\$"
)
FORM_FEED_CMD_RE = re.compile(r"\x0c(?=[A-Za-z])")
BACKSPACE_CMD_RE = re.compile(r"\x08(?=[A-Za-z])")
CARRIAGE_RETURN_CMD_RE = re.compile(r"\r(?=[A-Za-z])")


# ---------------------------------------------------------------------------
# Question & test paper parsing / Markdown links
# ---------------------------------------------------------------------------

LINE_OPT_RE = re.compile(r"^\s*(?:\(([A-Ea-e])\)|([A-Ea-e])[.)])\s+(.+?)\s*$")
MCQ_OPTION_RE = re.compile(r"(?m)^\s*([A-D])\.\s+(.+?)\s*$")
MCQ_ANSWER_RE = re.compile(r"^\s*([A-D])\.\s*(.+)$", re.DOTALL)
QUESTION_PREFIX_RE = re.compile(r"^\s*(?:Q\s*\d+[:.\)]|\d+[:.\)])\s+", re.IGNORECASE)
MATHS_EXPLAIN_START_RE = re.compile(
    r"^\s*(?:explain|describe|discuss)\b", re.IGNORECASE
)
META_REF_RE = re.compile(
    r"\b(?:page\s+\d+|fig(?:ure)?\.?\s+\d+(?:\.\d+)?|table\s+\d+(?:\.\d+)?)\b",
    re.IGNORECASE,
)
MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\((https?://[^)\s]+)\)")
MD_ANY_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
FIG_ALIAS_RE = re.compile(r"\[\[?(FIG_\d+)\]?\]|\b(FIG_\d+)\b")
ANY_URL_RE = re.compile(r"https?://[^\s)\]>]+")
MATH_EXPR_RE = re.compile(
    r"(```[\s\S]*?```|`[^`\n]+`|\\\$|\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|\$(?!\s)([^\n$]+?)\$)"
)
MATH_PLACEHOLDER_RE = re.compile(r"@@KBMATH_(\d+)@@")
BARE_LATEX_TEXT_RE = re.compile(r"\\text\{([^{}]*)\}")
SINGLE_PARAGRAPH_RE = re.compile(r"^\s*<p>([\s\S]*?)</p>\s*$")


# ---------------------------------------------------------------------------
# General formatting / filenames
# ---------------------------------------------------------------------------

WHITESPACE_RE = re.compile(r"\s+")
SLUG_UNSAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
