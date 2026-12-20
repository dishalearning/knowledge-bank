import tempfile
import unittest
from pathlib import Path

import pymupdf

from app.enums import QuestionDifficulty, QuestionType
from app.schemas import (
    BookTocExtraction,
    ExtractedChapterChunk,
    ExtractedFigure,
    Question,
    TocChapter,
)
from app.services import pdf_parser
from evals.datasets import (
    build_multi_batch_chapter_fixture,
    build_ncert_maths_2chp_fixture,
    build_question_eval_cases,
    build_toc_delayed_book_fixture,
    build_toc_offset_book_fixture,
)
from evals.graders import (
    bbox_containment,
    bbox_iou,
    bbox_precision,
    grade_chapter_extraction,
    grade_figure_bboxes,
    grade_question_set,
    grade_toc_extraction,
    page_range_iou,
)
from evals.run import _find_sliced_edge_words, _run_live_chapter_eval


def _build_golden_questions() -> list[Question]:
    questions: list[Question] = []
    letters = ["A", "B", "C", "D"]
    idx = 0
    for q_type in QuestionType:
        for diff in QuestionDifficulty:
            for k in range(2):
                idx += 1
                ans_letter = letters[idx % 4]
                if q_type == QuestionType.MCQ:
                    q_text = (
                        f"Which refractive property holds in optics scenario {idx}?\n"
                        f"A. Option alpha {idx}\n"
                        f"B. Option beta {idx}\n"
                        f"C. Option gamma {idx}\n"
                        f"D. Option delta {idx}"
                    )
                    opt_word = {"A": "alpha", "B": "beta", "C": "gamma", "D": "delta"}[
                        ans_letter
                    ]
                    a_text = f"{ans_letter}. Option {opt_word} {idx}"
                elif q_type == QuestionType.SHORT_ANSWER:
                    q_text = f"Define Snell's law parameter {idx}."
                    a_text = f"Parameter {idx} relates refractive indices via n1 sin(theta1) = n2 sin(theta2)."
                else:
                    q_text = (
                        f"Derive and explain total internal reflection condition {idx}."
                    )
                    a_text = f"When n1 > n2 and incidence exceeds arcsin(n2/n1), refraction ceases ({k})."
                questions.append(
                    Question(
                        difficulty=diff, type=q_type, question=q_text, answer=a_text
                    )
                )
    return questions


class EvalHarnessTests(unittest.TestCase):
    def test_bbox_and_page_range_iou_math(self):
        self.assertAlmostEqual(
            bbox_iou([100, 100, 300, 300], [100, 100, 300, 300]), 1.0
        )
        self.assertAlmostEqual(bbox_iou([0, 0, 100, 100], [200, 200, 300, 300]), 0.0)
        self.assertAlmostEqual(page_range_iou(4, 6, 4, 6), 1.0)
        self.assertAlmostEqual(page_range_iou(1, 3, 4, 6), 0.0)

    def test_fixtures_construct_valid_pdfs(self):
        book1 = build_toc_offset_book_fixture()
        self.assertTrue(book1.pdf_bytes.startswith(b"%PDF"))
        self.assertEqual(len(book1.expected_chapters), 2)

        book2 = build_toc_delayed_book_fixture()
        self.assertTrue(book2.pdf_bytes.startswith(b"%PDF"))
        self.assertFalse(book2.expect_pass1_toc_found)

        batch_pdf, batch_spec = build_multi_batch_chapter_fixture()
        self.assertTrue(batch_pdf.startswith(b"%PDF"))
        self.assertEqual(batch_spec.figures[0].pdf_page_number, 12)

        q_cases = build_question_eval_cases()
        self.assertEqual(len(q_cases), 4)

        ncert = build_ncert_maths_2chp_fixture()
        self.assertTrue(ncert.pdf_bytes.startswith(b"%PDF"))
        self.assertEqual(len(ncert.expected_chapters), 2)

    def test_graders_accept_golden_outputs_and_reject_failures(self):
        book1 = build_toc_offset_book_fixture()
        toc_ok = grade_toc_extraction(
            "golden_toc",
            book1.expected_toc,
            book1.expected_toc,
            excluded_sections=book1.excluded_sections,
            pass1_raw=BookTocExtraction(toc_found=True, chapters=book1.expected_toc),
            expect_pass1_found=True,
        )
        self.assertTrue(toc_ok.passed, toc_ok.checks)

        bad_toc = [
            TocChapter(
                title="Chapter 1: Optics and Refraction", start_page=1, end_page=3
            )
        ]
        toc_bad = grade_toc_extraction("bad_toc", bad_toc, book1.expected_toc)
        self.assertFalse(toc_bad.passed)

        ch1 = book1.expected_chapters[0]
        golden_ch1_md = (
            "## Chapter 1: Optics and Refraction\n\n"
            "Snell's law states $n_1 \\sin \\theta_1 = n_2 \\sin \\theta_2$ and total internal reflection occurs "
            "above critical angle $$\\theta_c = \\arcsin(n_2/n_1)$$. Crown Glass is 1.52, Diamond is 2.417, "
            "critical angle is 24.4 degrees. Optical fibres use this effect.\n\n"
            "![Figure 1.1: Refraction](https://s3.example.com/fig_1.png)"
        )
        with pymupdf.open(stream=book1.pdf_bytes, filetype="pdf") as doc:
            png1 = pdf_parser.crop_figure_png(
                doc[ch1.figures[0].pdf_page_number - 1], ch1.figures[0].bbox_2d
            )

        ch_ok = grade_chapter_extraction(
            "golden_chapter",
            golden_ch1_md,
            ch1,
            captured_figures=[
                {
                    "global_pdf_page": ch1.figures[0].pdf_page_number,
                    "bbox_2d": ch1.figures[0].bbox_2d,
                    "png_bytes": png1,
                }
            ],
            raw_chunks=[
                (
                    4,
                    6,
                    ExtractedChapterChunk(
                        content="Snell... [[FIGURE:fig_1]]",
                        figures=[
                            ExtractedFigure(
                                id="fig_1",
                                page_number=1,
                                caption="Figure 1.1: Refraction",
                                description="Light bending from air to water.",
                                bbox_2d=ch1.figures[0].bbox_2d,
                            )
                        ],
                    ),
                )
            ],
        )
        self.assertTrue(ch_ok.passed, ch_ok.checks)

        q_ok = grade_question_set(
            "golden_questions",
            _build_golden_questions(),
            min_total=18,
            min_per_bucket=2,
            forbidden_substrings=["https://", "![Figure"],
        )
        self.assertTrue(q_ok.passed, q_ok.checks)
        self.assertTrue(grade_question_set("empty", [], expect_empty=True).passed)

        bad_q = [
            Question(
                difficulty=QuestionDifficulty.EASY,
                type=QuestionType.MCQ,
                question="1. See Figure 1.1 on page 4.\nA. Yes\nB. No\nC. Maybe\nD. All of the above",
                answer="A. Yes",
            )
        ]
        self.assertFalse(
            grade_question_set(
                "bad_questions", bad_q, min_total=1, min_per_bucket=0
            ).passed
        )

        src_md = "Snell: $n_1 \\sin \\theta_1 = n_2 \\sin \\theta_2$\n![Fig 1.1](https://s3.example.com/fig1.png)"
        good_fig_q = [
            Question(
                difficulty=QuestionDifficulty.MEDIUM,
                type=QuestionType.SHORT_ANSWER,
                question="Using the diagram below, find the refracted medium:\n![Fig 1.1](https://s3.example.com/fig1.png)",
                answer="Water, where $n_2 = 1.333$.",
            )
        ]
        self.assertTrue(
            grade_question_set(
                "good_fig_eq",
                good_fig_q,
                source_text=src_md,
                min_total=1,
                require_equations=True,
                require_figures=True,
            ).passed
        )

        bad_fig_q = [
            Question(
                difficulty=QuestionDifficulty.HARD,
                type=QuestionType.SHORT_ANSWER,
                question="Find distance ∙∙∙29.\n![Fake](https://evil.example.com/x.png)",
                answer="Answer.",
            )
        ]
        bad_fig_checks = {
            c.name: c
            for c in grade_question_set(
                "bad_fig_eq",
                bad_fig_q,
                source_text=src_md,
                min_total=1,
                require_equations=True,
                require_figures=True,
            ).checks
        }
        self.assertFalse(bad_fig_checks["questions_use_latex_equations"].passed)
        self.assertFalse(bad_fig_checks["figure_urls_verbatim_and_wrapped"].passed)

        maths_explain_q = [
            Question(
                difficulty=QuestionDifficulty.EASY,
                type=QuestionType.LONG_ANSWER,
                question="Explain what a linear equation in one variable is.",
                answer="An equation of degree 1.",
            ),
            Question(
                difficulty=QuestionDifficulty.MEDIUM,
                type=QuestionType.SHORT_ANSWER,
                question="Solve $2x + 1 = 9$.",
                answer="$x = 4$.",
            ),
        ]
        maths_checks = {
            c.name: c
            for c in grade_question_set(
                "bad_maths_explain",
                maths_explain_q,
                min_total=1,
                forbid_maths_explain=True,
                required_source_problem_terms=["3x - 7", "48"],
            ).checks
        }
        self.assertFalse(maths_checks["no_maths_explain_prompts"].passed)
        self.assertFalse(maths_checks["existing_textbook_problems_included"].passed)

        good_maths_q = [
            Question(
                difficulty=QuestionDifficulty.EASY,
                type=QuestionType.SHORT_ANSWER,
                question="Solve $3x - 7 = 14$.",
                answer="$3x = 21 \\implies x = 7$.",
            ),
            Question(
                difficulty=QuestionDifficulty.MEDIUM,
                type=QuestionType.LONG_ANSWER,
                question="Find the breadth $x$ if the perimeter is $48\\text{ m}$.",
                answer="$2((2x + 4) + x) = 48 \\implies x = \\frac{20}{3}\\text{ m}$.",
            ),
        ]
        good_maths_checks = {
            c.name: c
            for c in grade_question_set(
                "good_maths",
                good_maths_q,
                min_total=2,
                forbid_maths_explain=True,
                required_source_problem_terms=["3x - 7", "48"],
            ).checks
        }
        self.assertTrue(good_maths_checks["no_maths_explain_prompts"].passed)
        self.assertTrue(good_maths_checks["existing_textbook_problems_included"].passed)

    def test_bbox_geometry_checks_catch_bad_crops(self):
        self.assertAlmostEqual(
            bbox_containment([100, 100, 300, 300], [100, 100, 200, 300]), 0.5
        )
        self.assertAlmostEqual(
            bbox_precision([100, 100, 300, 300], [0, 0, 400, 400]), 0.25
        )

        book1 = build_toc_offset_book_fixture()
        ch1 = book1.expected_chapters[0]
        gt_box = ch1.figures[0].bbox_2d
        with pymupdf.open(stream=book1.pdf_bytes, filetype="pdf") as doc:
            page = doc[ch1.figures[0].pdf_page_number - 1]
            good_png = pdf_parser.crop_figure_png(page, gt_box)
            blank_png = pdf_parser.crop_figure_png(page, [800, 750, 920, 950])

        # 1. Blank crop + full-page / footer bleed + duplicate overlap fail
        bad_checks = {
            c.name: c
            for c in grade_figure_bboxes(
                [
                    {
                        "global_pdf_page": 4,
                        "bbox_2d": [800, 750, 920, 950],
                        "png_bytes": blank_png,
                    },
                    {
                        "global_pdf_page": 4,
                        "bbox_2d": [10, 10, 990, 990],
                        "png_bytes": good_png,
                    },
                    {
                        "global_pdf_page": 4,
                        "bbox_2d": [15, 15, 985, 985],
                        "png_bytes": good_png,
                    },
                ],
                ch1.figures,
            )
        }
        self.assertFalse(bad_checks["bbox_valid_coordinates"].passed)
        self.assertFalse(bad_checks["bbox_no_duplicate_overlap"].passed)
        self.assertFalse(bad_checks["bbox_non_blank_crop"].passed)

        # 2. Clipped box fails gt_coverage; oversized box fails tightness
        clipped_box = [gt_box[0], gt_box[1], (gt_box[0] + gt_box[2]) // 2, gt_box[3]]
        clipped_checks = {
            c.name: c
            for c in grade_figure_bboxes(
                [{"global_pdf_page": 4, "bbox_2d": clipped_box, "png_bytes": good_png}],
                ch1.figures,
            )
        }
        self.assertFalse(clipped_checks["figure_bbox_gt_coverage"].passed)

        oversized_checks = {
            c.name: c
            for c in grade_figure_bboxes(
                [
                    {
                        "global_pdf_page": 4,
                        "bbox_2d": [50, 50, 950, 950],
                        "png_bytes": good_png,
                    }
                ],
                ch1.figures,
            )
        }
        self.assertFalse(oversized_checks["figure_bbox_tightness"].passed)

    def test_edge_text_bleed_check_catches_clipped_p30_crop(self):
        ncert = build_ncert_maths_2chp_fixture()
        with pymupdf.open(stream=ncert.pdf_bytes, filetype="pdf") as doc:
            p30 = doc[29]
            bad_box = [621, 237, 891, 760]
            clean_box = [640, 237, 891, 760]
            bad_png = pdf_parser.crop_figure_png(p30, bad_box)
            clean_png = pdf_parser.crop_figure_png(p30, clean_box)
            bad_words = _find_sliced_edge_words(p30, bad_box)
            clean_words = _find_sliced_edge_words(p30, clean_box)

        self.assertTrue(len(bad_words) > 0)
        self.assertEqual(clean_words, [])

        bad_res = {
            c.name: c
            for c in grade_figure_bboxes(
                [
                    {
                        "global_pdf_page": 30,
                        "bbox_2d": bad_box,
                        "png_bytes": bad_png,
                        "sliced_edge_words": bad_words,
                    }
                ]
            )
        }
        self.assertFalse(bad_res["bbox_no_clipped_edge_text"].passed)

        clean_res = {
            c.name: c
            for c in grade_figure_bboxes(
                [
                    {
                        "global_pdf_page": 30,
                        "bbox_2d": clean_box,
                        "png_bytes": clean_png,
                        "sliced_edge_words": clean_words,
                    }
                ]
            )
        }
        self.assertTrue(clean_res["bbox_no_clipped_edge_text"].passed)


class EvalArtifactSavingTests(unittest.IsolatedAsyncioTestCase):
    async def test_chapter_eval_saves_markdown_chunks_figures_and_overlays(self):
        from tests.test_pdf_parser import _make_fake_genai_client

        book1 = build_toc_offset_book_fixture()
        ch1 = book1.expected_chapters[0]
        client = _make_fake_genai_client(
            [
                ExtractedChapterChunk(
                    content=(
                        "Snell's law $n_1 \\sin \\theta_1 = n_2 \\sin \\theta_2$, critical angle "
                        "$$\\theta_c = \\arcsin(n_2/n_1)$$, Crown Glass 1.52, Diamond 2.417, 24.4, "
                        "Optical fibres reflection.\n\n[[FIGURE:fig_1]]"
                    ),
                    figures=[
                        ExtractedFigure(
                            id="fig_1",
                            page_number=1,
                            caption="Figure 1.1: Refraction",
                            description="Light bending across boundary.",
                            bbox_2d=ch1.figures[0].bbox_2d,
                        )
                    ],
                )
            ]
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = Path(tmpdir)
            rep = await _run_live_chapter_eval(
                client,
                case_name="live_chapter::test_save",
                pdf_bytes=book1.pdf_bytes,
                spec=ch1,
                run_judge=False,
                run_dir=run_dir,
            )
            case_dir = Path(rep.metadata["artifacts_dir"])
            self.assertTrue((case_dir / "chapter.md").is_file())
            self.assertTrue((case_dir / "raw_chunks.json").is_file())
            self.assertTrue((case_dir / "figures.json").is_file())
            self.assertTrue((case_dir / "figures" / "01_p4.png").is_file())
            self.assertTrue((case_dir / "figures" / "01_p4_overlay.png").is_file())
            self.assertIn(
                "Snell's law", (case_dir / "chapter.md").read_text(encoding="utf-8")
            )

    async def test_chapter_eval_flags_double_images_and_deduplicates_duplicate_placeholders(
        self,
    ):
        from tests.test_pdf_parser import _make_fake_genai_client

        book1 = build_toc_offset_book_fixture()
        ch1 = book1.expected_chapters[0]

        # 1. Grader directly rejects duplicate image URLs in final Markdown & duplicate chunk placeholders
        dup_md = (
            "Snell's law $n_1 \\sin \\theta_1 = n_2 \\sin \\theta_2$ (see ![Figure 1.1](https://s3.eval.local/fig_1.png)).\n\n"
            "![Figure 1.1](https://s3.eval.local/fig_1.png)"
        )
        dup_rep = grade_chapter_extraction(
            "dup_images_case",
            dup_md,
            ch1,
            raw_chunks=[
                (
                    4,
                    6,
                    ExtractedChapterChunk(
                        content="Inline ([[FIGURE:fig_1]]).\n\n[[FIGURE:fig_1]]",
                        figures=[
                            ExtractedFigure(
                                id="fig_1",
                                page_number=1,
                                caption="Figure 1.1: Refraction",
                                description="Light bending across boundary.",
                                bbox_2d=ch1.figures[0].bbox_2d,
                            )
                        ],
                    ),
                )
            ],
        )
        dup_checks = {c.name: c for c in dup_rep.checks}
        self.assertFalse(dup_checks["no_duplicate_figure_urls"].passed)
        self.assertFalse(dup_checks["chunk_unique_figure_placeholders"].passed)

        # 2. Live eval runner uses pdf_parser deduplication so saved chapter.md has the image only once
        client = _make_fake_genai_client(
            [
                ExtractedChapterChunk(
                    content=(
                        "Snell's law $n_1 \\sin \\theta_1 = n_2 \\sin \\theta_2$ ([[FIGURE:fig_1]]). "
                        "Critical angle $$\\theta_c = \\arcsin(n_2/n_1)$$, Crown Glass 1.52, Diamond 2.417, 24.4, "
                        "Optical fibres reflection.\n\n[[FIGURE:fig_1]]"
                    ),
                    figures=[
                        ExtractedFigure(
                            id="fig_1",
                            page_number=1,
                            caption="Figure 1.1: Refraction",
                            description="Light bending across boundary.",
                            bbox_2d=ch1.figures[0].bbox_2d,
                        )
                    ],
                )
            ]
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            rep = await _run_live_chapter_eval(
                client,
                case_name="live_chapter::dup_placeholder",
                pdf_bytes=book1.pdf_bytes,
                spec=ch1,
                run_judge=False,
                run_dir=Path(tmpdir),
            )
            saved_md = (Path(rep.metadata["artifacts_dir"]) / "chapter.md").read_text(
                encoding="utf-8"
            )
            checks = {c.name: c for c in rep.checks}
            self.assertEqual(
                saved_md.count("https://s3.eval.local/chapters/images/fig_1.png"), 1
            )
            self.assertIn("(Figure 1.1)", saved_md)
            self.assertTrue(checks["no_duplicate_figure_urls"].passed)
            self.assertFalse(checks["chunk_unique_figure_placeholders"].passed)


if __name__ == "__main__":
    unittest.main()
