import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException

import main
from app.enums import QuestionDifficulty, QuestionType
from app.schemas import (
    BookOut,
    ChapterOut,
    ChapterTokenUsage,
    GenerateQuestionsResponse,
    GlobalResponse,
    IngestBookResponse,
    Question,
    QuestionOut,
    TokenUsage,
)


class ApiRoutesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        transport = httpx.ASGITransport(app=main.app)
        self.client = httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        )

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_root_and_static_assets_return_200_with_no_store_header(self):
        for path, ctype in [
            ("/", "text/html"),
            ("/static/styles.css", "text/css"),
            ("/static/app.js", "javascript"),
        ]:
            res = await self.client.get(path)
            self.assertEqual(res.status_code, 200, path)
            self.assertEqual(res.headers.get("cache-control"), "no-store")
            self.assertIn(ctype, res.headers.get("content-type", ""))

    async def test_get_books_passes_query_params_and_returns_global_response(self):
        sample = [
            BookOut(
                id=1,
                name="Science",
                subject="Physics",
                grade=8,
                input_tokens=1000,
                output_tokens=200,
                cached_tokens=100,
                total_tokens=1200,
            )
        ]
        mock_get = AsyncMock(return_value=GlobalResponse(data=sample))
        with patch("app.routers.books.books_service.get_books", mock_get):
            res = await self.client.get("/books/?page=2&size=5&subject=Physics&grade=8")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["success"])
        self.assertEqual(
            body["data"],
            [
                {
                    "id": 1,
                    "name": "Science",
                    "subject": "Physics",
                    "grade": 8,
                    "input_tokens": 1000,
                    "output_tokens": 200,
                    "cached_tokens": 100,
                    "total_tokens": 1200,
                }
            ],
        )
        assert mock_get.await_args is not None
        called_params = mock_get.await_args.args[0]
        self.assertEqual(
            (
                called_params.page,
                called_params.size,
                called_params.subject,
                called_params.grade,
            ),
            (2, 5, "Physics", 8),
        )

    async def test_post_books_ingest_parses_multipart_and_validates_required_fields(
        self,
    ):
        ingest_resp = IngestBookResponse(
            book_id=1,
            toc=[("Ch 1", 0), ("Ch 2", 4)],
            input_tokens=500,
            output_tokens=120,
            cached_tokens=50,
            total_tokens=620,
            toc_usage=TokenUsage(
                input_tokens=100, output_tokens=20, cached_tokens=0, total_tokens=120
            ),
            chapters=[
                ChapterTokenUsage(
                    chapter_id=10,
                    name="Ch 1",
                    start_page=1,
                    end_page=4,
                    input_tokens=400,
                    output_tokens=100,
                    cached_tokens=50,
                    total_tokens=500,
                )
            ],
            response_time_ms=250,
        )
        mock_ingest = AsyncMock(return_value=GlobalResponse(data=ingest_resp))
        with patch("app.routers.books.books_service.ingest_book", mock_ingest):
            res = await self.client.post(
                "/books/ingest",
                files={"file": ("science.pdf", b"%PDF-1.4...", "application/pdf")},
                data={"name": "Science 8", "subject": "Science", "grade": "8"},
            )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.json()["data"],
            {
                "book_id": 1,
                "toc": [["Ch 1", 0], ["Ch 2", 4]],
                "input_tokens": 500,
                "output_tokens": 120,
                "cached_tokens": 50,
                "total_tokens": 620,
                "toc_usage": {
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "cached_tokens": 0,
                    "total_tokens": 120,
                },
                "chapters": [
                    {
                        "chapter_id": 10,
                        "name": "Ch 1",
                        "start_page": 1,
                        "end_page": 4,
                        "input_tokens": 400,
                        "output_tokens": 100,
                        "cached_tokens": 50,
                        "total_tokens": 500,
                    }
                ],
                "response_time_ms": 250,
            },
        )

        missing_name = await self.client.post(
            "/books/ingest",
            files={"file": ("science.pdf", b"%PDF-1.4...", "application/pdf")},
        )
        self.assertEqual(missing_name.status_code, 422)

    async def test_chapters_endpoints_return_chapters_and_content(self):
        mock_chps = AsyncMock(
            return_value=GlobalResponse(data=[ChapterOut(id=3, name="Light")])
        )
        mock_content = AsyncMock(
            return_value=GlobalResponse(data="Light reflects cleanly.")
        )

        with (
            patch("app.routers.chapters.chapters_service.get_chapters", mock_chps),
            patch("app.routers.chapters.chapters_service.get_chapter", mock_content),
        ):
            r_list = await self.client.get("/chapters/?book_id=9")
            r_text = await self.client.get("/chapters/content/3")

        self.assertEqual(r_list.status_code, 200)
        self.assertEqual(
            r_list.json()["data"],
            [
                {
                    "id": 3,
                    "name": "Light",
                    "input_tokens": None,
                    "output_tokens": None,
                    "cached_tokens": None,
                    "total_tokens": None,
                }
            ],
        )
        mock_chps.assert_awaited_once_with(9)

        self.assertEqual(r_text.status_code, 200)
        self.assertEqual(r_text.json()["data"], "Light reflects cleanly.")
        mock_content.assert_awaited_once_with(3)

    async def test_get_questions_filters_and_rejects_invalid_enum(self):
        q_out = [
            QuestionOut(
                id=11,
                chapter_id=3,
                difficulty=QuestionDifficulty.EASY,
                type=QuestionType.MCQ,
                question="Q?\nA. 1\nB. 2\nC. 3\nD. 4",
                answer="A. 1",
            )
        ]
        mock_get = AsyncMock(return_value=GlobalResponse(data=q_out))
        with patch("app.routers.questions.questions_service.get_questions", mock_get):
            res = await self.client.get(
                "/questions/?page=1&size=20&book_id=1&chapter_id=3&difficulty=easy&type=mcq"
            )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()["data"]), 1)

        bad_enum = await self.client.get("/questions/?difficulty=extreme")
        self.assertEqual(bad_enum.status_code, 422)

    async def test_post_questions_generate_returns_metrics_and_propagates_errors(self):
        gen_resp = GenerateQuestionsResponse(
            questions=[
                Question(
                    difficulty=QuestionDifficulty.MEDIUM,
                    type=QuestionType.SHORT_ANSWER,
                    question="Why does light bend?",
                    answer="Change in speed across media.",
                )
            ],
            input_tokens=800,
            output_tokens=120,
            cached_tokens=0,
            total_tokens=920,
            response_time_ms=650,
        )
        with patch(
            "app.routers.questions.questions_service.generate",
            new=AsyncMock(return_value=GlobalResponse(data=gen_resp)),
        ):
            res = await self.client.post("/questions/generate", json={"chapter_id": 3})

        self.assertEqual(res.status_code, 200)
        data = res.json()["data"]
        self.assertEqual(data["total_tokens"], 920)
        self.assertEqual(len(data["questions"]), 1)

        with patch(
            "app.routers.questions.questions_service.generate",
            new=AsyncMock(
                side_effect=HTTPException(status_code=404, detail="No readable content")
            ),
        ):
            err_res = await self.client.post(
                "/questions/generate", json={"chapter_id": 999}
            )
        self.assertEqual(err_res.status_code, 404)

        bad_body = await self.client.post("/questions/generate", json={})
        self.assertEqual(bad_body.status_code, 422)

    async def test_post_questions_export_pdf_validates_payload_and_calls_generator(
        self,
    ):
        payload = {
            "title": "AC & EMI Test",
            "grade": 12,
            "subject": "Physics",
            "questions": [
                {
                    "type": "mcq",
                    "question": "Unit of flux?\nA. Weber\nB. Tesla",
                    "answer": "A. Weber",
                }
            ],
        }
        with patch(
            "app.routers.questions.pdf_generator.generate_pdf_for_test",
            return_value=b"%PDF-1.7-mock",
        ) as mock_pdf:
            res = await self.client.post("/questions/export-pdf", json=payload)

        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["success"])
        called_req = mock_pdf.call_args.args[0]
        self.assertEqual(called_req.title, "AC & EMI Test")
        self.assertEqual(called_req.questions[0].type, QuestionType.MCQ)

        bad_type = await self.client.post(
            "/questions/export-pdf",
            json={
                "title": "Bad",
                "questions": [{"type": "essay", "question": "Q", "answer": "A"}],
            },
        )
        self.assertEqual(bad_type.status_code, 422)

    async def test_postman_collection_covers_all_openapi_routes(self):
        collection_path = (
            Path(__file__).resolve().parent.parent
            / "apis"
            / "knowledge-bank.postman_collection.json"
        )
        self.assertTrue(collection_path.is_file())
        data = json.loads(collection_path.read_text(encoding="utf-8"))
        self.assertIn("collection/v2.1.0", data["info"]["schema"])

        covered: set[tuple[str, str]] = set()
        for folder in data["item"]:
            for item in folder["item"]:
                req = item["request"]
                method = req["method"].lower()
                raw_path = "/" + "/".join(req["url"]["path"]).replace(
                    ":chapter_id", "{chapter_id}"
                )
                covered.add((method, raw_path))

        expected = {
            (method.lower(), path)
            for path, ops in main.app.openapi()["paths"].items()
            for method in ops
        }
        self.assertEqual(covered, expected)


if __name__ == "__main__":
    unittest.main()
