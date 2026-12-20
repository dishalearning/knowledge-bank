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

    def test_renders_latex_svg_equations_markdown_images_and_escapes_raw_html(self):
        req = GenerateTestPdfRequest(
            title="Wave Acoustics Test",
            grade=9,
            subject="Science",
            questions=[
                TestQuestionItem(
                    type=QuestionType.MCQ,
                    question=(
                        "**Compute** speed for $\\lambda = 2\\text{ m}$ and $\\nu = 170\\text{ Hz}$ <script>bad()</script>:\n"
                        "![Fig 1](https://storage.example.com/uploads/fig1.png)\n"
                        "A. $v = \\frac{1}{2}$\n"
                        "B. $v = 340\\text{ m s}^{-1}$"
                    ),
                    answer="B. $v = 340\\text{ m s}^{-1}$",
                ),
                TestQuestionItem(
                    type=QuestionType.LONG_ANSWER,
                    question="Derive $$v = \\lambda \\times \\nu$$ for a sound wave.",
                    answer="Since $\\nu = \\frac{1}{T}$, we get $$v = \\lambda \\times \\nu$$.",
                ),
            ],
        )

        html = render_test_html(req)
        self.assertIn("<strong>Compute</strong>", html)
        self.assertIn("&lt;script&gt;bad()&lt;/script&gt;", html)
        self.assertIn(
            '<img src="https://storage.example.com/uploads/fig1.png" alt="Fig 1"', html
        )
        self.assertIn('class="math-inline"', html)
        self.assertIn('class="math-display"', html)
        self.assertIn("data:image/svg+xml;base64,", html)
        self.assertNotIn(r"$$\lambda", html)

        # Render actual PDF with WeasyPrint (no external network URL) and verify vector math paths
        import pymupdf
        from weasyprint import HTML

        local_html = render_test_html(
            GenerateTestPdfRequest(
                title="Local Math Check",
                questions=[
                    TestQuestionItem(
                        type=QuestionType.SHORT_ANSWER,
                        question="Compute $v = \\frac{1}{T}$ and $$\\sqrt{x^2 + y^2}$$ in $\\text{ m s}^{-1}$.",
                        answer="$v = \\lambda \\times \\nu$",
                    ),
                    TestQuestionItem(
                        type=QuestionType.SHORT_ANSWER,
                        question="If you have \\text{₹}800 and save \\text{₹}250, find total.",
                        answer="\\text{₹}1050",
                    ),
                ],
            )
        )
        self.assertIn("₹800", local_html)
        self.assertIn("₹250", local_html)
        self.assertIn("₹1050", local_html)
        self.assertNotIn("\\text{₹}", local_html)
        self.assertIn('class="math-inline"', local_html)

        pdf_bytes = HTML(string=local_html).write_pdf()
        assert pdf_bytes is not None
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
            self.assertGreaterEqual(len(doc), 1)
            self.assertGreater(len(doc[0].get_drawings()), 0)


if __name__ == "__main__":
    unittest.main()
