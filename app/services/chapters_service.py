from sqlalchemy import select

from app.db import AsyncSessionLocal
from app.models import Chapter
from app.schemas import ChapterOut, GlobalResponse


async def get_chapters(book_id: int | None) -> GlobalResponse[list[ChapterOut]]:
    async with AsyncSessionLocal() as s:
        stmt = (
            select(Chapter)
            .where(Chapter.is_active.is_(True), Chapter.book_id == book_id)
            .order_by(Chapter.id.asc())
        )
        chps = (await s.scalars(stmt)).all()
        return GlobalResponse(data=[ChapterOut.model_validate(c) for c in chps])


async def get_chapter_text(chapter_id: int) -> str:
    """Return stored plain text for a chapter."""
    async with AsyncSessionLocal() as s:
        stmt = select(Chapter.content).where(
            Chapter.is_active.is_(True), Chapter.id == chapter_id
        )
        return (await s.scalar(stmt)) or ""


async def get_chapter(chapter_id: int) -> GlobalResponse[str]:
    return GlobalResponse(data=await get_chapter_text(chapter_id))
