import io
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException, UploadFile

from app.enums import QuestionDifficulty, QuestionType
from app.models import Book, Chapter
from app.models import Question as QuestionModel
from app.schemas import (
    BookIngestionUsage,
    BookOut,
    ChapterOut,
    ChapterTokenUsage,
    GenerateQuestionsRequest,
    GetBooksRequest,
    GetQuestionsRequest,
    IngestBookRequest,
    IngestBookResponse,
    Question,
    QuestionOut,
    QuestionSet,
    TokenUsage,
)
from app.services import books_service, chapters_service, questions_service


class _FakeScalarsResult:
    def __init__(self, items):
        self._items = items

    def all(self):
        return list(self._items)


class _FakeTransaction:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.session.committed = exc_type is None


class FakeAsyncSession:
    def __init__(self, *, scalar_value=None, scalars_items=None):
        self.scalar_value = scalar_value
        self.scalars_items = scalars_items or []
        self.added = []
        self.added_all = []
        self.statements = []
        self.committed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def begin(self):
        return _FakeTransaction(self)

    def add(self, obj):
        self.added.append(obj)

    def add_all(self, objs):
        self.added_all.extend(objs)

    async def flush(self):
        next_book_id = 1
        next_chapter_id = 10
        for obj in self.added:
            if isinstance(obj, Book) and getattr(obj, "id", None) is None:
                obj.id = next_book_id
                next_book_id += 1
            elif isinstance(obj, Chapter) and getattr(obj, "id", None) is None:
                obj.id = next_chapter_id
                next_chapter_id += 1

    async def scalar(self, stmt):
        self.statements.append(stmt)
        return self.scalar_value

    async def scalars(self, stmt):
        self.statements.append(stmt)
        return _FakeScalarsResult(self.scalars_items)


class ExtractTokenUsageTests(unittest.TestCase):
    def test_extracts_and_sums_usage_metadata_including_cached_tokens(self):
        messages = [
            SimpleNamespace(content="no usage"),
            SimpleNamespace(
                usage_metadata={
                    "input_tokens": 1000,
                    "output_tokens": 250,
                    "total_tokens": 1250,
                    "input_token_details": {"cache_read": 400},
                }
            ),
            SimpleNamespace(
                usage_metadata={
                    "input_tokens": 500,
                    "output_tokens": 100,
                    "total_tokens": 600,
                }
            ),
        ]
        self.assertEqual(
            questions_service._extract_token_usage(messages),
            (1500, 350, 400, 1850),
        )

    def test_returns_none_tuple_when_no_usage_metadata_found(self):
        self.assertEqual(
            questions_service._extract_token_usage(
                [SimpleNamespace(usage_metadata=None)]
            ),
            (None, None, None, None),
        )


class BooksServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_ingest_book_persists_book_chapters_and_strips_nul_bytes(self):
        session = FakeAsyncSession()
        pdf_upload = UploadFile(
            filename="science.pdf", file=io.BytesIO(b"%PDF-1.4\n...")
        )
        fake_doc = MagicMock()
        fake_doc.__len__.return_value = 4
        toc = [("Ch 1", 0)]
        book_map = [("Ch\x00 1", "Water boils at $100^{\\circ}\\text{C}$\x00.")]
        usage = BookIngestionUsage(
            input_tokens=1000,
            output_tokens=200,
            cached_tokens=300,
            total_tokens=1200,
            toc=TokenUsage(
                input_tokens=200, output_tokens=40, cached_tokens=0, total_tokens=240
            ),
            chapters=[
                ChapterTokenUsage(
                    name="Ch 1",
                    start_page=1,
                    end_page=4,
                    input_tokens=800,
                    output_tokens=160,
                    cached_tokens=300,
                    total_tokens=960,
                )
            ],
        )

        with (
            patch("app.services.books_service.pymupdf.open", return_value=fake_doc),
            patch("app.services.books_service.validate_pdf") as mock_validate,
            patch(
                "app.services.books_service.parse_pdf_with_ai",
                new=AsyncMock(return_value=(toc, book_map, usage)),
            ) as mock_parse,
            patch("app.services.books_service.AsyncSessionLocal", return_value=session),
        ):
            res = await books_service.ingest_book(
                pdf_upload,
                IngestBookRequest(name="Science 8", subject="Science", grade=8),
            )

        self.assertEqual(mock_validate.call_count, 2)
        mock_parse.assert_awaited_once()
        fake_doc.close.assert_called_once()
        self.assertTrue(res.success)
        self.assertIsInstance(res.data, IngestBookResponse)
        assert res.data is not None
        self.assertEqual(res.data.book_id, 1)
        self.assertEqual(res.data.toc, toc)
        self.assertEqual(res.data.input_tokens, 1000)
        self.assertEqual(res.data.output_tokens, 200)
        self.assertEqual(res.data.cached_tokens, 300)
        self.assertEqual(res.data.total_tokens, 1200)
        self.assertEqual(res.data.toc_usage, usage.toc)
        self.assertEqual(len(res.data.chapters), 1)
        self.assertEqual(res.data.chapters[0].chapter_id, 10)
        self.assertGreaterEqual(res.data.response_time_ms, 0)
        self.assertTrue(session.committed)
        self.assertEqual(len(session.added), 2)
        book_row, chapter_row = session.added
        self.assertIsInstance(book_row, Book)
        self.assertEqual(
            (book_row.name, book_row.subject, book_row.grade),
            ("Science 8", "Science", 8),
        )
        self.assertEqual(
            (
                book_row.input_tokens,
                book_row.output_tokens,
                book_row.cached_tokens,
                book_row.total_tokens,
            ),
            (1000, 200, 300, 1200),
        )
        self.assertIsInstance(chapter_row, Chapter)
        self.assertEqual(chapter_row.name, "Ch 1")
        self.assertEqual(chapter_row.content, "Water boils at $100^{\\circ}\\text{C}$.")
        self.assertEqual(
            (
                chapter_row.input_tokens,
                chapter_row.output_tokens,
                chapter_row.cached_tokens,
                chapter_row.total_tokens,
            ),
            (800, 160, 300, 960),
        )

    async def test_get_books_applies_filters_and_pagination(self):
        books = [Book(id=2, name="Science", subject="Science", grade=8)]
        session = FakeAsyncSession(scalars_items=books)

        with patch(
            "app.services.books_service.AsyncSessionLocal", return_value=session
        ):
            res = await books_service.get_books(
                GetBooksRequest(page=2, size=5, subject="Science", grade=8)
            )

        self.assertEqual(res.data, [BookOut.model_validate(b) for b in books])
        sql = str(session.statements[0].compile(compile_kwargs={"literal_binds": True}))
        self.assertIn("books.subject = 'Science'", sql)
        self.assertIn("books.grade = 8", sql)
        self.assertIn("LIMIT 5 OFFSET 5", sql)


class ChaptersServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_chapters_filters_by_book_id_and_orders_asc(self):
        chps = [Chapter(id=1, name="Light", content="...", book_id=1)]
        session = FakeAsyncSession(scalars_items=chps)
        with patch(
            "app.services.chapters_service.AsyncSessionLocal", return_value=session
        ):
            res = await chapters_service.get_chapters(1)
        self.assertEqual(res.data, [ChapterOut.model_validate(c) for c in chps])
        sql = str(session.statements[0].compile(compile_kwargs={"literal_binds": True}))
        self.assertIn("chapters.book_id = 1", sql)
        self.assertIn("ORDER BY chapters.id ASC", sql)

    async def test_get_chapter_text_returns_empty_string_when_missing(self):
        session = FakeAsyncSession(scalar_value=None)
        with patch(
            "app.services.chapters_service.AsyncSessionLocal", return_value=session
        ):
            text = await chapters_service.get_chapter_text(99)
        self.assertEqual(text, "")


class QuestionsServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_generate_raises_404_when_chapter_text_is_empty(self):
        with (
            patch(
                "app.services.questions_service.chapters_service.get_chapter_text",
                new=AsyncMock(return_value="   "),
            ),
            patch("app.services.questions_service.chat_agent.agent") as mock_agent,
            self.assertRaises(HTTPException) as ctx,
        ):
            await questions_service.generate(GenerateQuestionsRequest(chapter_id=10))
        self.assertEqual(ctx.exception.status_code, 404)
        mock_agent.ainvoke.assert_not_called()

    async def test_generate_wraps_ai_errors_as_502(self):
        mock_agent = SimpleNamespace(
            ainvoke=AsyncMock(side_effect=RuntimeError("quota exceeded"))
        )
        with (
            patch(
                "app.services.questions_service.chapters_service.get_chapter_text",
                new=AsyncMock(return_value="Light text"),
            ),
            patch("app.services.questions_service.chat_agent.agent", mock_agent),
            self.assertRaises(HTTPException) as ctx,
        ):
            await questions_service.generate(GenerateQuestionsRequest(chapter_id=10))
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertIn("quota exceeded", ctx.exception.detail)

    async def test_generate_raises_502_when_structured_response_missing(self):
        mock_agent = SimpleNamespace(
            ainvoke=AsyncMock(
                return_value={"messages": [], "structured_response": None}
            )
        )
        with (
            patch(
                "app.services.questions_service.chapters_service.get_chapter_text",
                new=AsyncMock(return_value="Light text"),
            ),
            patch("app.services.questions_service.chat_agent.agent", mock_agent),
            self.assertRaises(HTTPException) as ctx,
        ):
            await questions_service.generate(GenerateQuestionsRequest(chapter_id=10))
        self.assertEqual(ctx.exception.status_code, 502)

    async def test_generate_sanitizes_nul_bytes_persists_questions_and_returns_metrics(
        self,
    ):
        q1 = Question(
            difficulty=QuestionDifficulty.EASY,
            type=QuestionType.MCQ,
            question="At what temperature does acetone boil?\nA. 56 \x00\x00C\nB. 78 \x00\x00C\nC. 100 C\nD. 61 C",
            answer="A. 56 \x00\x00C",
        )
        ai_result = {
            "messages": [
                SimpleNamespace(
                    usage_metadata={
                        "input_tokens": 900,
                        "output_tokens": 150,
                        "total_tokens": 1050,
                        "input_token_details": {"cache_read": 200},
                    }
                )
            ],
            "structured_response": QuestionSet(questions=[q1]),
        }
        mock_agent = SimpleNamespace(ainvoke=AsyncMock(return_value=ai_result))
        session = FakeAsyncSession()

        with (
            patch(
                "app.services.questions_service.chapters_service.get_chapter_text",
                new=AsyncMock(return_value="Acetone boils at 56 C."),
            ),
            patch("app.services.questions_service.chat_agent.agent", mock_agent),
            patch(
                "app.services.questions_service.AsyncSessionLocal", return_value=session
            ),
        ):
            res = await questions_service.generate(
                GenerateQuestionsRequest(chapter_id=40)
            )

        self.assertTrue(res.success)
        assert res.data is not None
        self.assertEqual(len(res.data.questions), 1)
        self.assertNotIn("\x00", res.data.questions[0].question)
        self.assertNotIn("\x00", res.data.questions[0].answer)
        self.assertEqual(res.data.input_tokens, 900)
        self.assertEqual(res.data.output_tokens, 150)
        self.assertEqual(res.data.cached_tokens, 200)
        self.assertEqual(res.data.total_tokens, 1050)
        self.assertGreaterEqual(res.data.response_time_ms, 0)

        self.assertTrue(session.committed)
        self.assertEqual(len(session.added_all), 1)
        saved: QuestionModel = session.added_all[0]
        self.assertEqual(saved.chapter_id, 40)
        self.assertNotIn("\x00", saved.question)
        self.assertNotIn("\x00", saved.answer)

        invoked_payload = mock_agent.ainvoke.await_args.args[0]
        self.assertIn(
            "<chapter>\nAcetone boils at 56 C.\n</chapter>",
            invoked_payload["messages"][0]["content"],
        )

    async def test_get_questions_applies_book_chapter_difficulty_type_and_pagination(
        self,
    ):
        items = [
            QuestionModel(
                id=5,
                chapter_id=40,
                difficulty=QuestionDifficulty.HARD,
                type=QuestionType.LONG_ANSWER,
                question="Explain distillation.",
                answer="Distillation separates miscible liquids.",
            )
        ]
        session = FakeAsyncSession(scalars_items=items)

        with patch(
            "app.services.questions_service.AsyncSessionLocal", return_value=session
        ):
            res = await questions_service.get_questions(
                GetQuestionsRequest(
                    page=3,
                    size=10,
                    book_id=2,
                    chapter_id=40,
                    difficulty=QuestionDifficulty.HARD,
                    type=QuestionType.LONG_ANSWER,
                )
            )

        self.assertEqual(res.data, [QuestionOut.model_validate(q) for q in items])
        sql = str(session.statements[0].compile(compile_kwargs={"literal_binds": True}))
        self.assertIn("JOIN chapters", sql)
        self.assertIn("chapters.book_id = 2", sql)
        self.assertIn("questions.chapter_id = 40", sql)
        self.assertIn("questions.difficulty = 'hard'", sql)
        self.assertIn("questions.type = 'long_answer'", sql)
        self.assertIn("LIMIT 10 OFFSET 20", sql)

    def test_repair_latex_control_chars_recovers_json_escaped_commands(self):
        from app.services.text_utils import repair_latex_control_chars

        corrupted = (
            "Find speed ($v$), frequency ($\nu$), and wavelength ($\r{l}ambda$):\n"
            "A. $v = \x0crac{\nu}{\x08eta}$ at $340\text{ m s}^{-1}$ and $\nu_0$\n"
            "B. $v = \nu \times \rho$\n"
            "Salary $\\text{\\u20b9}5,00,000$ per year.\\n\\nNext line $\\nu \\neq 0$.\n"
            "Note: keep normal\nline breaks and \\lambda untouched."
        )
        repaired = repair_latex_control_chars(corrupted)
        self.assertIn(r"($\nu$)", repaired)
        self.assertIn(r"($\lambda$)", repaired)
        self.assertIn(r"\frac{\nu}{\beta}", repaired)
        self.assertIn(r"\text{ m s}^{-1}", repaired)
        self.assertIn(r"$\nu_0$", repaired)
        self.assertIn(r"\times \rho", repaired)
        self.assertIn(r"$\text{₹}5,00,000$", repaired)
        self.assertIn("per year.\n\nNext line $\\nu \\neq 0$.", repaired)
        self.assertIn("keep normal\nline breaks", repaired)

    def test_upload_image_and_get_url_returns_unsigned_url(self):
        from app.services import s3_service

        fake_s3 = MagicMock()
        with (
            patch.object(s3_service, "_s3", fake_s3),
            patch.object(
                s3_service.settings,
                "AWS_ENDPOINT_URL_S3",
                "https://storage.example.com/",
            ),
            patch.object(s3_service.settings, "BUCKET_NAME", "uploads"),
        ):
            img_url = s3_service.upload_image_and_get_url(b"\x89PNG\r\n\x1a\n")
            pdf_url = s3_service.upload_pdf_and_get_url(b"%PDF-1.4")

        self.assertRegex(
            img_url,
            r"^https://storage\.example\.com/uploads/chapters/images/[0-9a-f]{32}\.png$",
        )
        self.assertRegex(
            pdf_url,
            r"^https://storage\.example\.com/uploads/tests/[0-9a-f]{32}\.pdf$",
        )
        fake_s3.generate_presigned_url.assert_not_called()

    async def test_generate_aliases_and_restores_chapter_image_urls(self):
        long_url = (
            "https://storage.example.com/uploads/chapters/images/abc.png"
            "?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Expires=604800"
        )
        chapter_md = (
            "Look at the coordinate plot:\n"
            f"![Fig. 1.2: Coordinate plane]({long_url})\n"
            "*Axes X and Y intersecting at origin.*"
        )
        q1 = Question(
            difficulty=QuestionDifficulty.EASY,
            type=QuestionType.MCQ,
            question="Find the origin in:\n![Fig. 1.2: Coordinate plane](FIG_1)\nA. (0, 0)\nB. (1, 0)\nC. (0, 1)\nD. (1, 1)",
            answer="A. (0, 0)",
        )
        q2 = Question(
            difficulty=QuestionDifficulty.MEDIUM,
            type=QuestionType.SHORT_ANSWER,
            question="Using FIG_1, name the axes.",
            answer="X and Y axes.",
        )
        mock_agent = SimpleNamespace(
            ainvoke=AsyncMock(
                return_value={
                    "messages": [
                        SimpleNamespace(
                            usage_metadata={
                                "input_tokens": 200,
                                "output_tokens": 80,
                                "total_tokens": 280,
                            }
                        )
                    ],
                    "structured_response": QuestionSet(questions=[q1, q2]),
                }
            )
        )
        session = FakeAsyncSession()

        with (
            patch(
                "app.services.questions_service.chapters_service.get_chapter_text",
                new=AsyncMock(return_value=chapter_md),
            ),
            patch("app.services.questions_service.chat_agent.agent", mock_agent),
            patch(
                "app.services.questions_service.AsyncSessionLocal", return_value=session
            ),
        ):
            res = await questions_service.generate(
                GenerateQuestionsRequest(chapter_id=41)
            )

        invoked_prompt = mock_agent.ainvoke.await_args.args[0]["messages"][0]["content"]
        self.assertIn("![Fig. 1.2: Coordinate plane](FIG_1)", invoked_prompt)
        self.assertNotIn("X-Amz-Algorithm", invoked_prompt)
        assert res.data is not None
        self.assertIn(long_url, res.data.questions[0].question)
        self.assertNotIn("FIG_1", res.data.questions[0].question)
        self.assertIn(
            f"![Fig. 1.2: Coordinate plane]({long_url})",
            res.data.questions[1].question,
        )

    def test_s3_upload_wraps_boto_errors_as_502(self):
        from botocore.exceptions import ClientError

        from app.services import s3_service

        fake_s3 = MagicMock()
        fake_s3.put_object.side_effect = ClientError(
            {"Error": {"Code": "AccessDenied", "Message": "Access Denied"}},
            "PutObject",
        )
        with (
            patch.object(s3_service, "_s3", fake_s3),
            patch.object(s3_service.settings, "BUCKET_NAME", "uploads"),
            self.assertLogs("app.services.s3_service", level="ERROR"),
            self.assertRaises(HTTPException) as ctx,
        ):
            s3_service.upload_image_and_get_url(b"\x89PNG\r\n\x1a\n")

        self.assertEqual(ctx.exception.status_code, 502)
        self.assertIn("S3 upload failed", ctx.exception.detail)


if __name__ == "__main__":
    unittest.main()
