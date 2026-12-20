from typing import Annotated

from fastapi import APIRouter, Form, Query, UploadFile

from app.schemas import (
    BookOut,
    GetBooksRequest,
    GlobalResponse,
    IngestBookRequest,
    IngestBookResponse,
)
from app.services import books_service

router = APIRouter(prefix="/books")


@router.get("/")
async def get_books(
    params: Annotated[GetBooksRequest, Query()],
) -> GlobalResponse[list[BookOut]]:
    return await books_service.get_books(params)


@router.post("/ingest")
async def ingest_book(
    file: UploadFile, meta: Annotated[IngestBookRequest, Form()]
) -> GlobalResponse[IngestBookResponse]:
    return await books_service.ingest_book(file, meta)
