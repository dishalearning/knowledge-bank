import logging
import time

import pymupdf
from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select

from app.db import AsyncSessionLocal
from app.models import Book, Chapter
from app.schemas import (
    BookOut,
    ChapterTokenUsage,
    GetBooksRequest,
    GlobalResponse,
    IngestBookRequest,
    IngestBookResponse,
)
from app.services.pdf_parser import parse_pdf_with_ai, validate_pdf

logger = logging.getLogger(__name__)


async def ingest_book(
    file: UploadFile, meta: IngestBookRequest
) -> GlobalResponse[IngestBookResponse]:
    started_at = time.perf_counter()
    file_stream = await file.read()
    validate_pdf(file_stream, None)

    try:
        doc = pymupdf.open(stream=file_stream, filetype="pdf")
    except Exception as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, f"Invalid PDF file: {exc}"
        ) from exc

    try:
        validate_pdf(file_stream, doc)
        logger.info("Starting AI PDF parsing (%d pages)", len(doc))
        toc, book_map, usage = await parse_pdf_with_ai(file_stream, doc)
        logger.info("AI PDF parsing finished (%d chapters)", len(book_map))
    finally:
        if hasattr(doc, "close"):
            doc.close()

    chapter_usages = [item.model_copy() for item in usage.chapters]

    async with AsyncSessionLocal() as s, s.begin():
        book = Book(
            name=meta.name,
            grade=meta.grade,
            subject=meta.subject,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cached_tokens=usage.cached_tokens,
            total_tokens=usage.total_tokens,
        )
        s.add(book)

        chapter_rows: list[Chapter] = []
        for idx, (title, content) in enumerate(book_map):
            clean_title = title.replace("\x00", "").strip()[:200]
            ch_usage = chapter_usages[idx] if idx < len(chapter_usages) else None
            chp = Chapter(
                book=book,
                name=clean_title,
                content=content.replace("\x00", ""),
                input_tokens=ch_usage.input_tokens if ch_usage else None,
                output_tokens=ch_usage.output_tokens if ch_usage else None,
                cached_tokens=ch_usage.cached_tokens if ch_usage else None,
                total_tokens=ch_usage.total_tokens if ch_usage else None,
            )
            s.add(chp)
            chapter_rows.append(chp)

        await s.flush()
        for idx, chp in enumerate(chapter_rows):
            if idx < len(chapter_usages):
                chapter_usages[idx].chapter_id = chp.id
            else:
                chapter_usages.append(
                    ChapterTokenUsage(
                        chapter_id=chp.id,
                        name=chp.name,
                        start_page=toc[idx][1] + 1 if idx < len(toc) else 1,
                        end_page=toc[idx][1] + 1 if idx < len(toc) else 1,
                    )
                )

    elapsed_ms = round((time.perf_counter() - started_at) * 1000)
    return GlobalResponse(
        data=IngestBookResponse(
            book_id=book.id,
            toc=toc,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cached_tokens=usage.cached_tokens,
            total_tokens=usage.total_tokens,
            toc_usage=usage.toc,
            chapters=chapter_usages,
            response_time_ms=elapsed_ms,
        )
    )


async def get_books(params: GetBooksRequest) -> GlobalResponse[list[BookOut]]:

    async with AsyncSessionLocal() as s:
        stmt = select(Book).where(Book.is_active.is_(True))

        if params.subject is not None:
            stmt = stmt.where(Book.subject == params.subject)

        if params.grade is not None:
            stmt = stmt.where(Book.grade == params.grade)

        offset = max(params.page - 1, 0) * params.size
        stmt = stmt.order_by(Book.updated_at.desc()).limit(params.size).offset(offset)

        books = (await s.scalars(stmt)).all()
        return GlobalResponse(data=[BookOut.model_validate(b) for b in books])
