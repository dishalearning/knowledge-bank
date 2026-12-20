from pathlib import Path
from typing import Any

from jinja2 import Template

from app.enums import QuestionType
from app.regexes import LINE_OPT_RE
from app.schemas import GenerateTestPdfRequest, TestQuestionItem
from app.services.s3_service import upload_pdf_and_get_url
from app.services.text_utils import repair_latex_control_chars

BASE = Path(__file__).resolve().parents[2]
TEMPLATE_FILENAME = "test_template.html"

template = Template(
    (BASE / TEMPLATE_FILENAME).read_text(encoding="utf-8"), autoescape=True
)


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
    if max_len <= 16 and len(options) <= 4:
        return 4
    if max_len <= 42:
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

    return {
        "type": item.type.value,
        "question": text,
        "options": options,
        "option_cols": option_cols,
        "answer": repair_latex_control_chars(item.answer).strip(),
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

    html = render_test_html(req)
    pdf_bytes = HTML(string=html).write_pdf()
    if pdf_bytes is None:
        raise RuntimeError("WeasyPrint returned empty PDF bytes")
    return upload_pdf_and_get_url(pdf_bytes)
