import logging
import time
from collections.abc import Sequence

from fastapi import HTTPException, status
from sqlalchemy import select

from app.db import AsyncSessionLocal
from app.models import Chapter
from app.models import Question as QuestionModel
from app.schemas import (
    GenerateQuestionsRequest,
    GenerateQuestionsResponse,
    GetQuestionsRequest,
    GlobalResponse,
    QuestionOut,
    QuestionSet,
)
from app.services import chapters_service, chat_agent
from app.services.text_utils import (
    alias_markdown_images,
    repair_latex_control_chars,
    restore_markdown_images,
)

logger = logging.getLogger(__name__)


def _extract_token_usage(
    messages: Sequence[object],
) -> tuple[int | None, int | None, int | None, int | None]:
    input_total = 0
    output_total = 0
    cached_total = 0
    grand_total = 0
    found = False

    for msg in messages:
        usage = getattr(msg, "usage_metadata", None)
        if not isinstance(usage, dict):
            continue
        found = True
        input_total += int(usage.get("input_tokens") or 0)
        output_total += int(usage.get("output_tokens") or 0)
        grand_total += int(usage.get("total_tokens") or 0)
        input_details = usage.get("input_token_details")
        if isinstance(input_details, dict):
            cached_total += int(input_details.get("cache_read") or 0)

    if not found:
        return None, None, None, None
    return input_total, output_total, cached_total, grand_total


async def generate(
    req: GenerateQuestionsRequest,
) -> GlobalResponse[GenerateQuestionsResponse]:
    """Generate structured questions for a chapter, save them, and return usage metrics."""
    started_at = time.perf_counter()

    chapter_text = await chapters_service.get_chapter_text(req.chapter_id)
    if not chapter_text.strip():
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No readable content found for chapter {req.chapter_id}.",
        )
    prompt_chapter_text, image_aliases = alias_markdown_images(chapter_text)
    user_content = f"<chapter>\n{prompt_chapter_text}\n</chapter>\n\n"

    try:
        result = await chat_agent.agent.ainvoke(
            {"messages": [{"role": "user", "content": user_content}]}
        )
    except Exception as exc:
        logger.exception("AI agent invocation failed for chapter %s", req.chapter_id)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"AI request failed: {exc}",
        ) from exc

    all_messages = result.get("messages") or []
    turn_messages = all_messages[-1:]
    structured_response: QuestionSet | None = result.get("structured_response")
    if structured_response is None:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "AI agent did not return a structured response.",
        )

    input_tokens, output_tokens, cached_tokens, total_tokens = _extract_token_usage(
        turn_messages
    )
    elapsed_ms = round((time.perf_counter() - started_at) * 1000)

    for q in structured_response.questions:
        if q.question:
            q.question = repair_latex_control_chars(
                restore_markdown_images(q.question, image_aliases)
            )
        if q.answer:
            q.answer = repair_latex_control_chars(
                restore_markdown_images(q.answer, image_aliases)
            )

    if structured_response.questions:
        async with AsyncSessionLocal() as s, s.begin():
            s.add_all(
                [
                    QuestionModel(
                        chapter_id=req.chapter_id,
                        difficulty=q.difficulty,
                        type=q.type,
                        question=q.question,
                        answer=q.answer,
                    )
                    for q in structured_response.questions
                ]
            )

    return GlobalResponse(
        data=GenerateQuestionsResponse(
            questions=structured_response.questions,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
            total_tokens=total_tokens,
            response_time_ms=elapsed_ms,
        )
    )


async def get_questions(
    params: GetQuestionsRequest,
) -> GlobalResponse[list[QuestionOut]]:
    """Return saved questions filtered by chapter, book, difficulty, or type."""
    async with AsyncSessionLocal() as s:
        stmt = select(QuestionModel).where(QuestionModel.is_active.is_(True))

        if params.chapter_id is not None:
            stmt = stmt.where(QuestionModel.chapter_id == params.chapter_id)
        if params.book_id is not None:
            stmt = stmt.join(Chapter, QuestionModel.chapter_id == Chapter.id).where(
                Chapter.is_active.is_(True),
                Chapter.book_id == params.book_id,
            )
        if params.difficulty is not None:
            stmt = stmt.where(QuestionModel.difficulty == params.difficulty)
        if params.type is not None:
            stmt = stmt.where(QuestionModel.type == params.type)

        offset = max(params.page - 1, 0) * params.size
        stmt = stmt.order_by(QuestionModel.id.desc()).limit(params.size).offset(offset)

        questions = (await s.scalars(stmt)).all()
        return GlobalResponse(data=[QuestionOut.model_validate(q) for q in questions])
