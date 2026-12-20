"""LLM-as-a-Judge graders (text + multimodal vision) using Gemini structured output."""

import json
from typing import Any, Literal

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.config import settings
from app.schemas import Question
from evals.graders import CheckResult


class ChapterJudgeVerdict(BaseModel):
    faithfulness_score: int = Field(ge=1, le=5)
    formatting_and_math_score: int = Field(ge=1, le=5)
    completeness_score: int = Field(ge=1, le=5)
    issues: list[str]


class FigureCropJudgeVerdict(BaseModel):
    diagram_cleanly_framed: bool
    labels_not_clipped: bool
    no_excess_body_text: bool
    description_matches_image: bool
    framing_score: int = Field(ge=1, le=5)
    rationale: str


class QuestionQualityVerdict(BaseModel):
    groundedness_rate: float = Field(ge=0.0, le=1.0)
    mcq_unambiguity_rate: float = Field(ge=0.0, le=1.0)
    difficulty_alignment_score: int = Field(ge=1, le=5)
    chapter_span_coverage: Literal["opening_only", "partial", "full_chapter"]
    flagged_issues: list[str]


def _parse_verdict[T: BaseModel](response: object, schema_cls: type[T]) -> T:
    parsed = getattr(response, "parsed", None)
    if parsed is not None:
        return schema_cls.model_validate(parsed)
    raw_text = getattr(response, "text", None) or "{}"
    return schema_cls.model_validate(json.loads(raw_text))


async def judge_chapter_extraction(
    client: genai.Client,
    *,
    source_plain_text: str,
    extracted_markdown: str,
    judge_model: str | None = None,
) -> list[CheckResult]:
    """Judge semantic faithfulness, LaTeX/table formatting, and completeness of extracted chapter."""
    prompt = (
        "Compare the raw textbook source text against the digitized Markdown extraction.\n"
        "Score 1-5 on:\n"
        "- faithfulness_score: no hallucinated facts or altered formulas/numbers\n"
        "- formatting_and_math_score: clean Markdown headings/tables and valid LaTeX math\n"
        "- completeness_score: all sections, definitions, and worked examples preserved\n\n"
        f"<source_text>\n{source_plain_text[:120000]}\n</source_text>\n\n"
        f"<extracted_markdown>\n{extracted_markdown[:120000]}\n</extracted_markdown>"
    )
    response = await client.aio.models.generate_content(
        model=judge_model or settings.GEMINI_MODEL,
        contents=[prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ChapterJudgeVerdict,
            temperature=0.0,
        ),
    )
    verdict = _parse_verdict(response, ChapterJudgeVerdict)
    avg_norm = (
        verdict.faithfulness_score
        + verdict.formatting_and_math_score
        + verdict.completeness_score
    ) / 15.0
    return [
        CheckResult(
            name="judge_chapter_quality",
            passed=verdict.faithfulness_score >= 4 and verdict.completeness_score >= 4,
            score=avg_norm,
            details=(
                f"faith={verdict.faithfulness_score}/5, fmt={verdict.formatting_and_math_score}/5, "
                f"comp={verdict.completeness_score}/5, issues={verdict.issues[:3]}"
            ),
        )
    ]


async def judge_cropped_figure(
    client: genai.Client,
    *,
    png_bytes: bytes,
    caption: str,
    description: str,
    page_overlay_png: bytes | None = None,
    judge_model: str | None = None,
) -> CheckResult:
    """Multimodal vision judge: inspect the cropped PNG (and optional full-page red-box overlay)."""
    contents: list[Any] = []
    if page_overlay_png is not None:
        contents.append(
            types.Part.from_bytes(data=page_overlay_png, mime_type="image/png")
        )
    contents.append(types.Part.from_bytes(data=png_bytes, mime_type="image/png"))

    context_note = (
        "Image 1 is the full textbook page with a RED bounding box showing the predicted crop; "
        "Image 2 is the resulting cropped PNG.\n"
        if page_overlay_png is not None
        else "Inspect this cropped textbook figure PNG.\n"
    )
    prompt = (
        f"{context_note}"
        f"Caption: {caption}\n"
        f"Description: {description}\n\n"
        "Evaluate:\n"
        "1. diagram_cleanly_framed: true if it captures the full diagram/chart without missing parts or blank space.\n"
        "2. labels_not_clipped: true if axis labels/callouts/text inside the diagram are readable and not cut off by the red box/crop border.\n"
        "3. no_excess_body_text: true if the crop doesn't accidentally swallow large blocks of surrounding body paragraphs.\n"
        "4. description_matches_image: true if the description factually matches what is visible in the figure.\n"
        "5. framing_score: 1 (wrong/blank/severely clipped) to 5 (tight, crisp, complete diagram)."
    )
    contents.append(prompt)
    response = await client.aio.models.generate_content(
        model=judge_model or settings.GEMINI_MODEL,
        contents=contents,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=FigureCropJudgeVerdict,
            temperature=0.0,
        ),
    )
    verdict = _parse_verdict(response, FigureCropJudgeVerdict)
    passed = (
        verdict.diagram_cleanly_framed
        and verdict.labels_not_clipped
        and verdict.no_excess_body_text
        and verdict.description_matches_image
        and verdict.framing_score >= 4
    )
    return CheckResult(
        name="judge_multimodal_figure_crop",
        passed=passed,
        score=verdict.framing_score / 5.0,
        details=(
            f"score={verdict.framing_score}/5 framed={verdict.diagram_cleanly_framed} "
            f"clipped_ok={verdict.labels_not_clipped} tight_ok={verdict.no_excess_body_text} "
            f"desc_ok={verdict.description_matches_image} ({verdict.rationale})"
        ),
    )


async def judge_question_set(
    client: genai.Client,
    *,
    chapter_text: str,
    questions: list[Question],
    sample_limit: int = 18,
    judge_model: str | None = None,
) -> list[CheckResult]:
    """Judge sampled questions for strict chapter groundedness, MCQ unambiguity, and span coverage."""
    if not questions:
        return []

    step = max(1, len(questions) // sample_limit)
    sampled = questions[::step][:sample_limit]
    serialized = [q.model_dump(mode="json") for q in sampled]

    prompt = (
        "You are a strict pedagogy & grounding evaluator.\n"
        "Evaluate the sampled generated questions against ONLY the <chapter> text below:\n"
        "- groundedness_rate (0.0-1.0): fraction of sampled questions & answers strictly supported by <chapter> with NO outside facts.\n"
        "- mcq_unambiguity_rate (0.0-1.0): fraction of sampled MCQs that have exactly ONE clearly correct answer and plausible distractors.\n"
        "- difficulty_alignment_score (1-5): whether easy/medium/hard labels match cognitive demand.\n"
        "- chapter_span_coverage: whether questions span 'opening_only', 'partial', or 'full_chapter'.\n"
        "- flagged_issues: list any hallucinated, ambiguous, missing textbook worked-examples/exercises, "
        "maths essay prompts ('Explain what X is' instead of solving), or diagram-dependent questions "
        "(note: questions that embed an exact ![caption](url) image from <chapter> are valid and self-contained).\n\n"
        f"<chapter>\n{chapter_text[:120000]}\n</chapter>\n\n"
        f"<sampled_questions>\n{json.dumps(serialized, ensure_ascii=False, indent=2)}\n</sampled_questions>"
    )
    response = await client.aio.models.generate_content(
        model=judge_model or settings.GEMINI_MODEL,
        contents=[prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=QuestionQualityVerdict,
            temperature=0.0,
        ),
    )
    verdict = _parse_verdict(response, QuestionQualityVerdict)
    return [
        CheckResult(
            name="judge_question_groundedness",
            passed=verdict.groundedness_rate >= 0.9,
            score=verdict.groundedness_rate,
            details=f"grounded={verdict.groundedness_rate:.2f}, issues={verdict.flagged_issues[:3]}",
        ),
        CheckResult(
            name="judge_mcq_unambiguity",
            passed=verdict.mcq_unambiguity_rate >= 0.9,
            score=verdict.mcq_unambiguity_rate,
            details=f"unambiguous={verdict.mcq_unambiguity_rate:.2f}",
        ),
        CheckResult(
            name="judge_difficulty_and_span",
            passed=verdict.difficulty_alignment_score >= 4
            and verdict.chapter_span_coverage == "full_chapter",
            score=(verdict.difficulty_alignment_score / 5.0)
            * (1.0 if verdict.chapter_span_coverage == "full_chapter" else 0.6),
            details=f"diff={verdict.difficulty_alignment_score}/5, span={verdict.chapter_span_coverage}",
        ),
    ]
