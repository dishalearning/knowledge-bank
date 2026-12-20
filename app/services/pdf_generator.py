import base64
import html
import re
from pathlib import Path
from typing import Any

import mistune
from jinja2 import Template
from ziamath.zmath import Math

from app.enums import QuestionType
from app.regexes import (
    BARE_LATEX_TEXT_RE,
    LINE_OPT_RE,
    MATH_EXPR_RE,
    MATH_PLACEHOLDER_RE,
    SINGLE_PARAGRAPH_RE,
)
from app.schemas import GenerateTestPdfRequest, TestQuestionItem
from app.services.s3_service import upload_pdf_and_get_url
from app.services.text_utils import repair_latex_control_chars

BASE = Path(__file__).resolve().parents[2]
TEMPLATE_FILENAME = "test_template.html"

template = Template(
    (BASE / TEMPLATE_FILENAME).read_text(encoding="utf-8"), autoescape=True
)
_markdown = mistune.create_markdown(
    escape=True,
    hard_wrap=True,
    plugins=["table"],
)


def _protect_math_expressions(
    text: str,
) -> tuple[str, list[tuple[str, bool] | None]]:
    """Replace LaTeX math spans with placeholders before Markdown rendering."""
    tokens: list[tuple[str, bool] | None] = []

    def _sub(match: re.Match[str]) -> str:
        raw = match.group(0)
        if raw.startswith("`"):
            return raw
        if raw == r"\$":
            idx = len(tokens)
            tokens.append(None)
            return f"@@KBMATH_{idx}@@"

        display_mode = False
        expr = raw
        if (
            raw.startswith("$$")
            and raw.endswith("$$")
            or raw.startswith(r"\[")
            and raw.endswith(r"\]")
        ):
            display_mode = True
            expr = raw[2:-2]
        elif raw.startswith(r"\(") and raw.endswith(r"\)"):
            expr = raw[2:-2]
        elif raw.startswith("$") and raw.endswith("$"):
            expr = raw[1:-1]

        idx = len(tokens)
        tokens.append((expr.strip(), display_mode))
        return f"@@KBMATH_{idx}@@"

    return MATH_EXPR_RE.sub(_sub, text), tokens


def _render_latex_svg_img(
    expr: str,
    *,
    display_mode: bool,
    size: float,
) -> str:
    """Render a LaTeX expression to a baseline-aligned SVG <img> for WeasyPrint."""
    if not expr:
        return ""
    try:
        math_obj = Math.fromlatex(expr, size=size, inline=not display_mode)
        w, h = math_obj.getsize()
        y0 = math_obj.getyofst()
        svg_bytes = math_obj.svg().encode("utf-8")
        b64 = base64.b64encode(svg_bytes).decode("ascii")
        alt = html.escape(expr, quote=True)
        if display_mode:
            return (
                '<span class="math-block">'
                f'<img class="math-display" src="data:image/svg+xml;base64,{b64}" '
                f'style="width:{w:.2f}pt;height:{h:.2f}pt;max-width:100%;" alt="{alt}" />'
                "</span>"
            )
        return (
            f'<img class="math-inline" src="data:image/svg+xml;base64,{b64}" '
            f'style="width:{w:.2f}pt;height:{h:.2f}pt;vertical-align:{y0:.2f}pt;" alt="{alt}" />'
        )
    except Exception:
        escaped = html.escape(expr)
        if display_mode:
            return f'<span class="math-block"><code class="math-fallback">{escaped}</code></span>'
        return f'<code class="math-fallback">{escaped}</code>'


def render_markdown_math_html(
    text: str,
    *,
    inline: bool = False,
    math_size: float = 9.8,
) -> str:
    """Convert Markdown + LaTeX into WeasyPrint-safe HTML with SVG math equations."""
    repaired = repair_latex_control_chars(text).strip()
    if not repaired:
        return ""

    protected, tokens = _protect_math_expressions(repaired)
    protected = BARE_LATEX_TEXT_RE.sub(r"\1", protected)
    rendered = str(_markdown(protected)).strip()

    if tokens:

        def _restore(match: re.Match[str]) -> str:
            idx = int(match.group(1))
            if idx >= len(tokens):
                return ""
            entry = tokens[idx]
            if entry is None:
                return "$"
            expr, display_mode = entry
            return _render_latex_svg_img(
                expr, display_mode=display_mode, size=math_size
            )

        rendered = MATH_PLACEHOLDER_RE.sub(_restore, rendered)

    if inline:
        single_p = SINGLE_PARAGRAPH_RE.match(rendered)
        if single_p and 'class="math-block"' not in single_p.group(1):
            return single_p.group(1)

    return rendered


def _split_mcq_question(text: str) -> tuple[str, list[str]]:
    """Split line-separated MCQ options (A./B./C./D.) from the question stem."""
    lines = text.splitlines()
    first_opt_idx: int | None = None
    letters: list[str] = []
    options: list[str] = []

    for idx, line in enumerate(lines):
        match = LINE_OPT_RE.match(line)
        if match:
            if first_opt_idx is None:
                first_opt_idx = idx
            letters.append((match.group(1) or match.group(2)).lower())
            options.append(match.group(3).strip())
        elif first_opt_idx is not None and line.strip():
            return text.strip(), []

    expected = [chr(ord("a") + i) for i in range(len(letters))]
    if first_opt_idx is not None and len(letters) >= 2 and letters == expected:
        return "\n".join(lines[:first_opt_idx]).strip(), options

    return text.strip(), []


def _choose_option_cols(options: list[str]) -> int:
    """Pick 1, 2, or 4 option columns based on the longest option text."""
    max_len = max(len(opt) for opt in options)
    if max_len <= 18 and len(options) <= 4:
        return 4
    if max_len <= 44:
        return 2
    return 1


def _format_question(item: TestQuestionItem) -> dict[str, Any]:
    """Prepare a validated question item for template rendering."""
    text = repair_latex_control_chars(item.question).strip()
    options: list[str] = []
    option_cols = 2

    if item.type == QuestionType.MCQ and text:
        text, options = _split_mcq_question(text)
        if options:
            option_cols = _choose_option_cols(options)

    answer = repair_latex_control_chars(item.answer).strip()
    return {
        "type": item.type.value,
        "question": text,
        "question_html": render_markdown_math_html(text, inline=False, math_size=9.8),
        "options": options,
        "options_html": [
            render_markdown_math_html(opt, inline=True, math_size=9.6)
            for opt in options
        ],
        "option_cols": option_cols,
        "answer": answer,
        "answer_html": render_markdown_math_html(answer, inline=True, math_size=9.2),
    }


def render_test_html(req: GenerateTestPdfRequest) -> str:
    """Render HTML for a test paper from the frontend PDF request payload."""
    questions = [_format_question(q) for q in req.questions]
    return template.render(
        title=req.title.strip(),
        grade=req.grade,
        subject=req.subject.strip() if req.subject else None,
        show_answers=req.show_answers,
        questions=questions,
    )


def generate_pdf_for_test(req: GenerateTestPdfRequest) -> str:
    """Render PDF bytes for a test paper from the frontend PDF request payload."""
    # Lazy import avoids failing module load when GTK/Pango runtime is absent (e.g. Windows tests).
    from weasyprint import HTML

    html_str = render_test_html(req)
    pdf_bytes = HTML(string=html_str).write_pdf()
    if pdf_bytes is None:
        raise RuntimeError("WeasyPrint returned empty PDF bytes")
    return upload_pdf_and_get_url(pdf_bytes)
