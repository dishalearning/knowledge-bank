import unittest

from pydantic import ValidationError
from sqlalchemy.orm import configure_mappers

from app.enums import QuestionDifficulty, QuestionType
from app.models import Book, Chapter
from app.models import Question as QuestionModel
from app.prompts.loader import load_prompt
from app.schemas import (
    GenerateQuestionsRequest,
    GenerateQuestionsResponse,
    GetBooksRequest,
    GetQuestionsRequest,
    GlobalResponse,
    Question,
    QuestionSet,
)


class EnumAndSchemaTests(unittest.TestCase):
    def test_enums_match_expected_string_values(self):
        self.assertEqual(
            [d.value for d in QuestionDifficulty], ["easy", "medium", "hard"]
        )
        self.assertEqual(
            [t.value for t in QuestionType], ["mcq", "short_answer", "long_answer"]
        )
        self.assertEqual(QuestionDifficulty.EASY, "easy")
        self.assertEqual(QuestionType.MCQ, "mcq")

    def test_global_response_defaults(self):
        resp = GlobalResponse(data={"ok": True})
        self.assertTrue(resp.success)
        self.assertEqual(resp.data, {"ok": True})
        self.assertIsNone(resp.error)
        self.assertIsNone(resp.trace_id)

    def test_question_rejects_invalid_enum_values(self):
        with self.assertRaises(ValidationError):
            Question(
                difficulty="impossible",  # type: ignore[arg-type]
                type=QuestionType.MCQ,
                question="Q",
                answer="A",
            )
        with self.assertRaises(ValidationError):
            Question(
                difficulty=QuestionDifficulty.EASY,
                type="essay",  # type: ignore[arg-type]
                question="Q",
                answer="A",
            )

    def test_question_set_and_generate_response_defaults(self):
        q = Question(
            difficulty=QuestionDifficulty.MEDIUM,
            type=QuestionType.SHORT_ANSWER,
            question="State Ohm's law.",
            answer="V = IR.",
        )
        qs = QuestionSet(questions=[q])
        self.assertEqual(len(qs.questions), 1)

        res = GenerateQuestionsResponse(questions=[q], response_time_ms=120)
        self.assertIsNone(res.input_tokens)
        self.assertIsNone(res.output_tokens)
        self.assertIsNone(res.cached_tokens)
        self.assertIsNone(res.total_tokens)
        self.assertEqual(res.response_time_ms, 120)

    def test_request_defaults(self):
        books_req = GetBooksRequest()
        self.assertEqual((books_req.page, books_req.size), (1, 10))
        self.assertIsNone(books_req.subject)
        self.assertIsNone(books_req.grade)

        q_req = GetQuestionsRequest()
        self.assertEqual((q_req.page, q_req.size), (1, 20))
        self.assertIsNone(q_req.chapter_id)
        self.assertIsNone(q_req.book_id)
        self.assertIsNone(q_req.difficulty)
        self.assertIsNone(q_req.type)

        gen_req = GenerateQuestionsRequest(chapter_id=7)
        self.assertEqual(gen_req.chapter_id, 7)


class PromptAndMapperTests(unittest.TestCase):
    def test_load_prompt_reads_and_caches_tutor_prompt(self):
        first = load_prompt("tutor")
        second = load_prompt("tutor")
        self.assertIs(first, second)
        self.assertIn("mcq", first)
        self.assertIn("short_answer", first)
        self.assertIn("long_answer", first)

    def test_load_prompt_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            load_prompt("nonexistent_prompt_file")

    def test_sqlalchemy_mappers_configure_cleanly(self):
        configure_mappers()
        self.assertEqual(Book.__tablename__, "books")
        self.assertEqual(Chapter.__tablename__, "chapters")
        self.assertEqual(QuestionModel.__tablename__, "questions")


if __name__ == "__main__":
    unittest.main()
