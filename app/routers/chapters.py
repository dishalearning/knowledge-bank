from typing import Annotated

from fastapi import APIRouter, Query

from app.schemas import ChapterOut, GetChaptersRequest, GlobalResponse
from app.services import chapters_service

router = APIRouter(prefix="/chapters")


@router.get("/")
async def get_chapters(
    params: Annotated[GetChaptersRequest, Query()],
) -> GlobalResponse[list[ChapterOut]]:
    return await chapters_service.get_chapters(params.book_id)


@router.get("/content/{chapter_id}")
async def get_content(chapter_id: int) -> GlobalResponse[str]:
    return await chapters_service.get_chapter(chapter_id)
