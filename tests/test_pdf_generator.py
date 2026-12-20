import unittest

from app.enums import QuestionType
from app.schemas import GenerateTestPdfRequest, TestQuestionItem
from app.services.pdf_generator import _format_question, render_test_html


class PdfGeneratorTests(unittest.TestCase):
    def test_splits_mcq_options_and_selects_column_layout(self):
        short_mcq = TestQuestionItem(
            type=QuestionType.MCQ,
            question="Unit of inductance?\nA. Henry\nB. Tesla\nC. Weber\nD. Farad",
            answer="A. Henry",
        )
        formatted_short = _format_question(short_mcq)
        self.assertEqual(formatted_short["type"], "mcq")
        self.assertEqual(formatted_short["question"], "Unit of inductance?")
        self.assertEqual(
            formatted_short["options"], ["Henry", "Tesla", "Weber", "Farad"]
        )
        self.assertEqual(formatted_short["option_cols"], 4)

        long_mcq = TestQuestionItem(
            type=QuestionType.MCQ,
            question=(
                "Core of transformer is laminated so that:\n"
                "A. ratio of voltage in primary and secondary may be increased\n"
                "B. energy losses due to eddy currents may be minimised\n"
                "C. weight of transformer may be reduced\n"
                "D. rusting may be prevented"
            ),
            answer="B. energy losses due to eddy currents may be minimised",
        )
        self.assertEqual(_format_question(long_mcq)["option_cols"], 1)

    def test_renders_mixed_question_types_with_title_subject_grade_and_answer_key(self):
        req = GenerateTestPdfRequest(
            title="AC and EMI Worksheet",
            grade=12,
            subject="Physics",
            questions=[
                TestQuestionItem(
                    type=QuestionType.SHORT_ANSWER,
                    question="Compare A. AC and B. DC in two points.",
                    answer="AC reverses periodically; DC flows in one direction.",
                ),
                TestQuestionItem(
                    type=QuestionType.MCQ,
                    question="SI unit of magnetic flux:\nA. Weber\nB. Tesla\nC. Ohm\nD. Volt",
                    answer="A. Weber",
                ),
                TestQuestionItem(
                    type=QuestionType.LONG_ANSWER,
                    question="Derive average power in an L-C-R series AC circuit.",
                    answer="P_avg = V_rms * I_rms * cos(phi).",
                ),
            ],
        )

        html = render_test_html(req)
        self.assertIn("AC and EMI Worksheet", html)
        self.assertIn("Physics · Class 12", html)
        for i in range(1, 4):
            self.assertIn(f'<span class="q-num">{i}.</span>', html)
        self.assertIn("q-type-short_answer", html)
        self.assertIn("q-type-mcq", html)
        self.assertIn("q-type-long_answer", html)
        self.assertIn("cols-4", html)
        self.assertIn("Answer Key", html)
        self.assertNotIn("answer-line", html)


if __name__ == "__main__":
    unittest.main()
