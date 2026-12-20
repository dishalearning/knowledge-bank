from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.enums import QuestionDifficulty, QuestionType

### base 

T = TypeVar("T")


class GlobalResponse(BaseModel, Generic[T]):
    success: bool = True
    data: T | None = None
    error: Any = None
    trace_id: str | None = None


class TokenUsage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    total_tokens: int | None = None


### books

class GetBooksRequest(BaseModel):
    page: int = 1
    size: int = 10
    subject: str | None = None
    grade: int | None = None
    
class BookOut(TokenUsage):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    name: str
    subject: str | None = None
    grade: int | None = None


class ChapterTokenUsage(TokenUsage):
    chapter_id: int | None = None
    name: str
    start_page: int
    end_page: int


class BookIngestionUsage(TokenUsage):
    toc: TokenUsage | None = None
    chapters: list[ChapterTokenUsage] = Field(default_factory=list)


class IngestBookRequest(BaseModel):
    name: str
    subject: str | None = None
    grade: int | None = None


class IngestBookResponse(TokenUsage):
    book_id: int | None = None
    toc: list[tuple[str, int]]
    toc_usage: TokenUsage | None = None
    chapters: list[ChapterTokenUsage] = Field(default_factory=list)
    response_time_ms: int


class TocChapter(BaseModel):
    title: str
    start_page: int
    end_page: int


class BookTocExtraction(BaseModel):
    toc_found: bool
    chapters: list[TocChapter]


class ExtractedFigure(BaseModel):
    id: str
    page_number: int
    caption: str
    description: str
    bbox_2d: list[int]


class ExtractedChapterChunk(BaseModel):
    content: str
    figures: list[ExtractedFigure]
    
    
### chapters

class GetChaptersRequest(BaseModel):
    book_id: int | None = None
    
class ChapterOut(TokenUsage):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    name: str
    
### questions

class Question(BaseModel):
    difficulty: QuestionDifficulty
    type: QuestionType
    question: str
    answer: str 
    
class QuestionSet(BaseModel):
    questions: list[Question]


class GenerateQuestionsRequest(BaseModel):
    chapter_id: int


class GenerateQuestionsResponse(QuestionSet, TokenUsage):
    response_time_ms: int
    
class QuestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    chapter_id: int
    difficulty: QuestionDifficulty
    type: QuestionType
    question: str
    answer: str


class GetQuestionsRequest(BaseModel):
    page: int = 1
    size: int = 20
    chapter_id: int | None = None
    book_id: int | None = None
    difficulty: QuestionDifficulty | None = None
    type: QuestionType | None = None


class TestQuestionItem(BaseModel):
    type: QuestionType
    question: str
    answer: str


class GenerateTestPdfRequest(BaseModel):
    title: str
    grade: int | str | None = None
    subject: str | None = None
    show_answers: bool = True
    questions: list[TestQuestionItem]