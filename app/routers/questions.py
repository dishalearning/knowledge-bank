import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.schemas import (
    GenerateQuestionsRequest,
    GenerateQuestionsResponse,
    GenerateTestPdfRequest,
    GetQuestionsRequest,
    GlobalResponse,
    QuestionOut,
)
from app.services import pdf_generator, questions_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/questions")


@router.get("/")
async def get_questions(
    params: Annotated[GetQuestionsRequest, Query()],
) -> GlobalResponse[list[QuestionOut]]:
    return await questions_service.get_questions(params)


@router.post("/generate")
async def generate(
    req: GenerateQuestionsRequest,
) -> GlobalResponse[GenerateQuestionsResponse]:
    return await questions_service.generate(req)


@router.post("/export-pdf")
async def export_pdf(req: GenerateTestPdfRequest) -> GlobalResponse[str]:
    try:
        pdf_url = await asyncio.to_thread(pdf_generator.generate_pdf_for_test, req)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("PDF generation failed for title %r", req.title)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"PDF generation failed: {exc}",
        ) from exc
    return GlobalResponse(data=pdf_url)
