"""Deterministic code graders for TOC detection, chapter extraction, figure bboxes, and question sets."""

from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

import pymupdf

from app.enums import QuestionDifficulty, QuestionType
from app.regexes import (
    ANY_URL_RE,
    FIGURE_PLACEHOLDER_RE,
    MATHS_EXPLAIN_START_RE,
    MCQ_ANSWER_RE,
    MCQ_OPTION_RE,
    MD_IMAGE_RE,
    META_REF_RE,
    QUESTION_PREFIX_RE,
    WHITESPACE_RE,
)
from app.schemas import (
    BookTocExtraction,
    ExtractedChapterChunk,
    Question,
    TocChapter,
)
from evals.datasets import ExpectedChapterSpec, ExpectedFigureSpec


@dataclass
class CheckResult:
    """Single named metric or assertion within an eval."""

    name: str
    passed: bool
    score: float  # 0.0 to 1.0
    details: str = ""


@dataclass
class EvalReport:
    """Aggregated eval result for one test case."""

    case_name: str
    category: str
    checks: list[CheckResult] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks) if self.checks else False

    @property
    def score(self) -> float:
        if not self.checks:
            return 0.0
        return sum(c.score for c in self.checks) / len(self.checks)


def _bbox_area(box: list[int]) -> int:
    if len(box) != 4:
        return 0
    y1, x1, y2, x2 = box
    if y2 <= y1 or x2 <= x1:
        return 0
    return (y2 - y1) * (x2 - x1)


def _bbox_intersection_area(box_a: list[int], box_b: list[int]) -> int:
    if len(box_a) != 4 or len(box_b) != 4:
        return 0
    ay1, ax1, ay2, ax2 = box_a
    by1, bx1, by2, bx2 = box_b
    if ay2 <= ay1 or ax2 <= ax1 or by2 <= by1 or bx2 <= bx1:
        return 0
    inter_y1 = max(ay1, by1)
    inter_x1 = max(ax1, bx1)
    inter_y2 = min(ay2, by2)
    inter_x2 = min(ax2, bx2)
    if inter_y2 <= inter_y1 or inter_x2 <= inter_x1:
        return 0
    return (inter_y2 - inter_y1) * (inter_x2 - inter_x1)


def bbox_iou(box_a: list[int], box_b: list[int]) -> float:
    """Compute Intersection-over-Union for [ymin, xmin, ymax, xmax] boxes."""
    inter_area = _bbox_intersection_area(box_a, box_b)
    if inter_area == 0:
        return 0.0
    union = _bbox_area(box_a) + _bbox_area(box_b) - inter_area
    return inter_area / union if union > 0 else 0.0


def bbox_containment(gt_box: list[int], pred_box: list[int]) -> float:
    """Fraction of ground-truth box covered by predicted box (recall / non-clipping)."""
    gt_area = _bbox_area(gt_box)
    if gt_area == 0:
        return 0.0
    return _bbox_intersection_area(gt_box, pred_box) / gt_area


def bbox_precision(gt_box: list[int], pred_box: list[int]) -> float:
    """Fraction of predicted box inside ground-truth box (tightness / no excess text)."""
    pred_area = _bbox_area(pred_box)
    if pred_area == 0:
        return 0.0
    return _bbox_intersection_area(gt_box, pred_box) / pred_area


def _is_non_blank_png(png_bytes: bytes) -> tuple[bool, str]:
    """Verify cropped PNG is valid, non-tiny, and contains non-white visual content."""
    if not isinstance(png_bytes, (bytes, bytearray)) or not png_bytes.startswith(
        b"\x89PNG"
    ):
        return False, "invalid PNG bytes"
    try:
        pix = pymupdf.Pixmap(png_bytes)
    except (RuntimeError, ValueError) as exc:
        return False, f"unreadable PNG: {exc}"

    if pix.width < 20 or pix.height < 20:
        return False, f"tiny crop ({pix.width}x{pix.height})"

    samples = pix.samples
    stride = pix.n
    total_pixels = pix.width * pix.height
    step = max(1, total_pixels // 2500)
    non_white = 0
    sampled = 0
    for idx in range(0, total_pixels, step):
        off = idx * stride
        if off + min(3, stride) > len(samples):
            break
        sampled += 1
        if stride >= 3:
            if samples[off] < 245 or samples[off + 1] < 245 or samples[off + 2] < 245:
                non_white += 1
        elif samples[off] < 245:
            non_white += 1

    ratio = (non_white / sampled) if sampled else 0.0
    if ratio < 0.005:
        return False, f"blank crop (non_white={ratio:.3%})"
    return True, f"{pix.width}x{pix.height} non_white={ratio:.1%}"


def _match_figures_one_to_one(
    expected_figs: list[ExpectedFigureSpec],
    captured_figures: list[dict[str, Any]],
) -> list[tuple[ExpectedFigureSpec, dict[str, Any] | None, float]]:
    """Greedily match expected figures 1-to-1 to predicted figures on the same page by IoU."""
    candidates: list[tuple[float, int, int]] = []
    for e_idx, exp in enumerate(expected_figs):
        for p_idx, pred in enumerate(captured_figures):
            if pred.get("global_pdf_page") != exp.pdf_page_number:
                continue
            iou = bbox_iou(pred.get("bbox_2d", []), exp.bbox_2d)
            if iou > 0.0:
                candidates.append((iou, e_idx, p_idx))

    candidates.sort(key=lambda item: item[0], reverse=True)
    used_exp: set[int] = set()
    used_pred: set[int] = set()
    matches: dict[int, tuple[dict[str, Any], float]] = {}

    for iou, e_idx, p_idx in candidates:
        if e_idx in used_exp or p_idx in used_pred:
            continue
        used_exp.add(e_idx)
        used_pred.add(p_idx)
        matches[e_idx] = (captured_figures[p_idx], iou)

    result: list[tuple[ExpectedFigureSpec, dict[str, Any] | None, float]] = []
    for e_idx, exp in enumerate(expected_figs):
        if e_idx in matches:
            pred, iou = matches[e_idx]
            result.append((exp, pred, iou))
        else:
            result.append((exp, None, 0.0))
    return result


def grade_figure_bboxes(
    captured_figures: list[dict[str, Any]],
    expected_figures: list[ExpectedFigureSpec] | None = None,
    *,
    min_expected_figures: int = 0,
) -> list[CheckResult]:
    """Run geometry, non-overlap, blank-crop, and ground-truth IoU/coverage/tightness checks."""
    checks: list[CheckResult] = []
    expected_figs = expected_figures or []
    required_count = max(len(expected_figs), min_expected_figures)

    if required_count > 0:
        fig_count_ok = len(captured_figures) >= required_count
        count_ratio = min(len(captured_figures), required_count) / required_count
        checks.append(
            CheckResult(
                name="figure_recall",
                passed=fig_count_ok,
                score=count_ratio,
                details=f"expected>={required_count}, detected={len(captured_figures)}",
            )
        )

    if captured_figures:
        coord_errors: list[str] = []
        for idx, fig_rec in enumerate(captured_figures):
            box = fig_rec.get("bbox_2d")
            if (
                not isinstance(box, list)
                or len(box) != 4
                or not all(isinstance(v, int) for v in box)
            ):
                coord_errors.append(f"fig[{idx}] invalid format: {box}")
                continue
            ymin, xmin, ymax, xmax = box
            if not (0 <= ymin < ymax <= 1000 and 0 <= xmin < xmax <= 1000):
                coord_errors.append(f"fig[{idx}] out of bounds/inverted: {box}")
                continue
            w, h = xmax - xmin, ymax - ymin
            if w < 30 or h < 30:
                coord_errors.append(f"fig[{idx}] too small ({w}x{h})")
            elif w * h > 750_000:
                coord_errors.append(
                    f"fig[{idx}] covers whole page ({(w * h) / 10000:.0f}%)"
                )
            elif ymax > 968:
                coord_errors.append(
                    f"fig[{idx}] bleeds into bottom banner (ymax={ymax})"
                )

        valid_coord_rate = (len(captured_figures) - len(coord_errors)) / len(
            captured_figures
        )
        checks.append(
            CheckResult(
                name="bbox_valid_coordinates",
                passed=len(coord_errors) == 0,
                score=valid_coord_rate,
                details="; ".join(coord_errors[:4])
                if coord_errors
                else f"{len(captured_figures)}/{len(captured_figures)} valid",
            )
        )

        dup_pairs: list[str] = []
        for i in range(len(captured_figures)):
            for j in range(i + 1, len(captured_figures)):
                if captured_figures[i].get("global_pdf_page") != captured_figures[
                    j
                ].get("global_pdf_page"):
                    continue
                pair_iou = bbox_iou(
                    captured_figures[i].get("bbox_2d", []),
                    captured_figures[j].get("bbox_2d", []),
                )
                if pair_iou >= 0.65:
                    dup_pairs.append(
                        f"p{captured_figures[i].get('global_pdf_page')}:iou={pair_iou:.2f}"
                    )
        checks.append(
            CheckResult(
                name="bbox_no_duplicate_overlap",
                passed=len(dup_pairs) == 0,
                score=1.0 if not dup_pairs else 0.0,
                details=f"duplicates={dup_pairs}"
                if dup_pairs
                else "no overlapping duplicates",
            )
        )

        non_blank_ok = 0
        blank_reasons: list[str] = []
        for idx, fig_rec in enumerate(captured_figures):
            ok, msg = _is_non_blank_png(fig_rec.get("png_bytes") or b"")
            if ok:
                non_blank_ok += 1
            else:
                blank_reasons.append(f"fig[{idx}]:{msg}")
        checks.append(
            CheckResult(
                name="bbox_non_blank_crop",
                passed=non_blank_ok == len(captured_figures),
                score=non_blank_ok / len(captured_figures),
                details=f"{non_blank_ok}/{len(captured_figures)} non-blank"
                + (f" ({'; '.join(blank_reasons[:3])})" if blank_reasons else ""),
            )
        )

        with_edge_info = [f for f in captured_figures if "sliced_edge_words" in f]
        if with_edge_info:
            clean_edges = [f for f in with_edge_info if not f.get("sliced_edge_words")]
            bleed_samples = [
                f"p{f.get('global_pdf_page')}:{(f.get('sliced_edge_words') or [])[:4]}"
                for f in with_edge_info
                if f.get("sliced_edge_words")
            ]
            checks.append(
                CheckResult(
                    name="bbox_no_clipped_edge_text",
                    passed=len(clean_edges) == len(with_edge_info),
                    score=len(clean_edges) / len(with_edge_info),
                    details=(
                        f"{len(clean_edges)}/{len(with_edge_info)} clean"
                        + (
                            f" (sliced={'; '.join(bleed_samples[:4])})"
                            if bleed_samples
                            else ""
                        )
                    ),
                )
            )

    if expected_figs:
        matched = _match_figures_one_to_one(expected_figs, captured_figures)
        ious = [iou for _, _, iou in matched]
        coverages = [
            bbox_containment(exp.bbox_2d, pred["bbox_2d"]) if pred is not None else 0.0
            for exp, pred, _ in matched
        ]
        precisions = [
            bbox_precision(exp.bbox_2d, pred["bbox_2d"]) if pred is not None else 0.0
            for exp, pred, _ in matched
        ]

        avg_iou = sum(ious) / len(expected_figs)
        avg_cov = sum(coverages) / len(expected_figs)
        avg_prec = sum(precisions) / len(expected_figs)

        checks.append(
            CheckResult(
                name="figure_bbox_iou",
                passed=avg_iou >= 0.45,
                score=avg_iou,
                details=f"avg_iou={avg_iou:.2f}, per_fig={[round(x, 2) for x in ious]}",
            )
        )
        checks.append(
            CheckResult(
                name="figure_bbox_gt_coverage",
                passed=avg_cov >= 0.75,
                score=avg_cov,
                details=f"avg_coverage={avg_cov:.2f}, per_fig={[round(x, 2) for x in coverages]}",
            )
        )
        checks.append(
            CheckResult(
                name="figure_bbox_tightness",
                passed=avg_prec >= 0.50,
                score=avg_prec,
                details=f"avg_precision={avg_prec:.2f}, per_fig={[round(x, 2) for x in precisions]}",
            )
        )

    return checks


def page_range_iou(a_start: int, a_end: int, b_start: int, b_end: int) -> float:
    """Compute 1D inclusive page-range IoU."""
    if a_end < a_start or b_end < b_start:
        return 0.0
    inter = max(0, min(a_end, b_end) - max(a_start, b_start) + 1)
    union = (a_end - a_start + 1) + (b_end - b_start + 1) - inter
    return inter / union if union > 0 else 0.0


def _normalize_text(text: str) -> str:
    return WHITESPACE_RE.sub(" ", text).strip().lower()


def _title_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, _normalize_text(a), _normalize_text(b)).ratio()


def grade_toc_extraction(
    case_name: str,
    predicted: list[TocChapter],
    expected: list[TocChapter],
    *,
    excluded_sections: list[str] | None = None,
    pass1_raw: BookTocExtraction | None = None,
    expect_pass1_found: bool | None = None,
    allow_extra_trailing_chapters: bool = False,
) -> EvalReport:
    """Grade extracted TOC chapters against expected 1-based PDF page ranges."""
    checks: list[CheckResult] = []

    if pass1_raw is not None and expect_pass1_found is not None:
        routed_ok = pass1_raw.toc_found is expect_pass1_found
        checks.append(
            CheckResult(
                name="pass1_routing",
                passed=routed_ok,
                score=1.0 if routed_ok else 0.0,
                details=f"expected toc_found={expect_pass1_found}, got {pass1_raw.toc_found}",
            )
        )

    if allow_extra_trailing_chapters:
        count_ok = len(predicted) >= len(expected)
        count_score = 1.0 if count_ok else (len(predicted) / max(len(expected), 1))
        compared = predicted[: len(expected)]
    else:
        count_ok = len(predicted) == len(expected)
        count_score = min(len(predicted), len(expected)) / max(
            len(predicted), len(expected), 1
        )
        compared = predicted
    checks.append(
        CheckResult(
            name="chapter_count",
            passed=count_ok,
            score=1.0 if count_ok else count_score,
            details=f"expected {'>=' if allow_extra_trailing_chapters else ''}{len(expected)}, got {len(predicted)}",
        )
    )

    if excluded_sections:
        leaked = [
            ch.title
            for ch in predicted
            if any(
                _normalize_text(ex) == _normalize_text(ch.title)
                or _normalize_text(ex) in _normalize_text(ch.title)
                for ex in excluded_sections
            )
        ]
        checks.append(
            CheckResult(
                name="front_back_matter_excluded",
                passed=len(leaked) == 0,
                score=1.0 if not leaked else 0.0,
                details=f"leaked={leaked}" if leaked else "none excluded leaked",
            )
        )

    pair_count = min(len(compared), len(expected))
    if expected:
        title_sims = [
            _title_similarity(compared[i].title, expected[i].title)
            for i in range(pair_count)
        ]
        avg_title_sim = sum(title_sims) / len(expected)
        checks.append(
            CheckResult(
                name="title_similarity",
                passed=avg_title_sim >= 0.75 and pair_count == len(expected),
                score=avg_title_sim,
                details=f"avg={avg_title_sim:.2f}",
            )
        )

        ious = [
            page_range_iou(
                compared[i].start_page,
                compared[i].end_page,
                expected[i].start_page,
                expected[i].end_page,
            )
            for i in range(pair_count)
        ]
        avg_iou = sum(ious) / len(expected)
        exact_matches = sum(
            1
            for i in range(pair_count)
            if compared[i].start_page == expected[i].start_page
            and compared[i].end_page == expected[i].end_page
        )
        checks.append(
            CheckResult(
                name="page_range_iou",
                passed=avg_iou >= 0.85 and pair_count == len(expected),
                score=avg_iou,
                details=f"avg_iou={avg_iou:.2f}, exact={exact_matches}/{len(expected)}",
            )
        )

    return EvalReport(
        case_name=case_name,
        category="toc",
        checks=checks,
        metadata={"predicted": [c.model_dump() for c in predicted]},
    )


def _check_balanced_latex(content: str) -> tuple[bool, str]:
    """Verify $$...$$ and $...$ math delimiters are balanced (ignoring escaped \\$)."""
    scrubbed = content.replace("\\$", "")
    display_count = scrubbed.count("$$")
    if display_count % 2 != 0:
        return False, f"unbalanced $$ delimiters ({display_count})"

    without_display = scrubbed.replace("$$", "")
    inline_count = without_display.count("$")
    if inline_count % 2 != 0:
        return False, f"unbalanced $ delimiters ({inline_count})"
    return True, "balanced"


def grade_chapter_extraction(
    case_name: str,
    content: str,
    spec: ExpectedChapterSpec,
    *,
    captured_figures: list[dict[str, Any]] | None = None,
    raw_chunks: list[tuple[int, int, ExtractedChapterChunk]] | None = None,
) -> EvalReport:
    """Grade extracted chapter Markdown, LaTeX, noise removal, and figure cropping/bboxes."""
    checks: list[CheckResult] = []
    norm_content = _normalize_text(content)

    # 1. Required key terms / numbers
    if spec.required_terms:
        hits = [t for t in spec.required_terms if t.lower() in norm_content]
        recall = len(hits) / len(spec.required_terms)
        missing = [t for t in spec.required_terms if t.lower() not in norm_content]
        checks.append(
            CheckResult(
                name="required_term_recall",
                passed=recall >= 0.85,
                score=recall,
                details=f"{len(hits)}/{len(spec.required_terms)}"
                + (f" missing={missing}" if missing else ""),
            )
        )

    # 2. Required LaTeX tokens & balanced math delimiters
    latex_balanced, latex_msg = _check_balanced_latex(content)
    checks.append(
        CheckResult(
            name="latex_balanced_delimiters",
            passed=latex_balanced,
            score=1.0 if latex_balanced else 0.0,
            details=latex_msg,
        )
    )

    if spec.required_latex_tokens:
        found_latex = [tok for tok in spec.required_latex_tokens if tok in content]
        latex_recall = len(found_latex) / len(spec.required_latex_tokens)
        missing_latex = [
            tok for tok in spec.required_latex_tokens if tok not in content
        ]
        checks.append(
            CheckResult(
                name="latex_token_recall",
                passed=latex_recall >= 0.66,
                score=latex_recall,
                details=f"{len(found_latex)}/{len(spec.required_latex_tokens)}"
                + (f" missing={missing_latex}" if missing_latex else ""),
            )
        )

    # 3. Noise suppression (running headers)
    if spec.forbidden_noise:
        leaked_noise = [n for n in spec.forbidden_noise if n.lower() in norm_content]
        checks.append(
            CheckResult(
                name="header_footer_suppressed",
                passed=not leaked_noise,
                score=1.0 if not leaked_noise else 0.0,
                details=f"leaked={leaked_noise}" if leaked_noise else "clean",
            )
        )

    # 4. Hyphenated word rejoining
    if spec.rejoined_words:
        rejoined_hits = [w for w in spec.rejoined_words if w.lower() in norm_content]
        rejoined_score = len(rejoined_hits) / len(spec.rejoined_words)
        checks.append(
            CheckResult(
                name="hyphenated_words_rejoined",
                passed=rejoined_score == 1.0,
                score=rejoined_score,
                details=f"{len(rejoined_hits)}/{len(spec.rejoined_words)}",
            )
        )

    # 5. No leftover [[FIGURE:...]] placeholders and no duplicate image URLs after assembly
    unresolved = FIGURE_PLACEHOLDER_RE.findall(content)
    checks.append(
        CheckResult(
            name="no_unresolved_figure_placeholders",
            passed=len(unresolved) == 0,
            score=1.0 if not unresolved else 0.0,
            details=f"unresolved={unresolved}" if unresolved else "none",
        )
    )

    img_urls = [url for _, url in MD_IMAGE_RE.findall(content)]
    dup_urls = sorted({url for url in img_urls if img_urls.count(url) > 1})
    checks.append(
        CheckResult(
            name="no_duplicate_figure_urls",
            passed=len(dup_urls) == 0,
            score=1.0 if not dup_urls else 0.0,
            details=f"duplicates={dup_urls}" if dup_urls else "unique",
        )
    )

    # 6. Raw chunk placeholder & chunk-relative page bounds (if chunk outputs captured)
    if raw_chunks is not None:
        out_of_bounds: list[str] = []
        missing_placeholders: list[str] = []
        duplicate_placeholders: list[str] = []
        for batch_start, batch_end, chunk in raw_chunks:
            batch_pages = batch_end - batch_start + 1
            for fig in chunk.figures:
                if not (1 <= fig.page_number <= batch_pages):
                    out_of_bounds.append(
                        f"{fig.id}:page={fig.page_number} not in 1..{batch_pages}"
                    )
                ph_count = chunk.content.count(f"[[FIGURE:{fig.id}]]")
                if ph_count == 0:
                    missing_placeholders.append(fig.id)
                elif ph_count > 1:
                    duplicate_placeholders.append(f"{fig.id}x{ph_count}")

        checks.append(
            CheckResult(
                name="chunk_relative_page_numbers",
                passed=len(out_of_bounds) == 0,
                score=1.0 if not out_of_bounds else 0.0,
                details="; ".join(out_of_bounds)
                if out_of_bounds
                else "all within chunk bounds",
            )
        )
        checks.append(
            CheckResult(
                name="chunk_figure_placeholders_present",
                passed=len(missing_placeholders) == 0,
                score=1.0 if not missing_placeholders else 0.0,
                details=f"missing={missing_placeholders}"
                if missing_placeholders
                else "all present",
            )
        )
        checks.append(
            CheckResult(
                name="chunk_unique_figure_placeholders",
                passed=len(duplicate_placeholders) == 0,
                score=1.0 if not duplicate_placeholders else 0.0,
                details=f"duplicates={duplicate_placeholders}"
                if duplicate_placeholders
                else "unique",
            )
        )

    # 7. Figure & bounding-box geometry checks (works both with and without ground-truth boxes)
    if captured_figures is not None:
        checks.extend(
            grade_figure_bboxes(
                captured_figures,
                spec.figures,
                min_expected_figures=spec.min_expected_figures,
            )
        )

    return EvalReport(
        case_name=case_name,
        category="chapter",
        checks=checks,
        metadata={
            "content_length": len(content),
            "figure_count": len(captured_figures or []),
        },
    )


def grade_question_set(
    case_name: str,
    questions: list[Question],
    *,
    source_text: str | None = None,
    expect_empty: bool = False,
    min_total: int = 0,
    min_per_bucket: int = 0,
    require_equations: bool = False,
    require_figures: bool = False,
    forbid_maths_explain: bool = False,
    required_source_problem_terms: list[str] | None = None,
    forbidden_substrings: list[str] | None = None,
) -> EvalReport:
    """Grade structured QuestionSet outputs against tutor.md deterministic constraints."""
    checks: list[CheckResult] = []

    if expect_empty:
        is_empty = len(questions) == 0
        checks.append(
            CheckResult(
                name="empty_chapter_produces_no_questions",
                passed=is_empty,
                score=1.0 if is_empty else 0.0,
                details=f"count={len(questions)}",
            )
        )
        return EvalReport(case_name=case_name, category="questions", checks=checks)

    # 1. Total count
    total_ok = len(questions) >= min_total
    total_score = min(1.0, len(questions) / max(min_total, 1))
    checks.append(
        CheckResult(
            name="total_question_count",
            passed=total_ok,
            score=total_score,
            details=f"got {len(questions)} (min={min_total})",
        )
    )

    # 2. 3x3 (type x difficulty) coverage matrix
    bucket_counts = Counter((q.type, q.difficulty) for q in questions)
    all_buckets = [(t, d) for t in QuestionType for d in QuestionDifficulty]
    covered_buckets = sum(
        1 for b in all_buckets if bucket_counts[b] >= max(1, min_per_bucket)
    )
    if min_per_bucket > 0:
        checks.append(
            CheckResult(
                name="type_difficulty_matrix_coverage",
                passed=covered_buckets == len(all_buckets),
                score=covered_buckets / len(all_buckets),
                details=f"{covered_buckets}/9 buckets >= {min_per_bucket}: { {f'{t.value}_{d.value}': bucket_counts[(t, d)] for t, d in all_buckets} }",
            )
        )

    # 3. MCQ formatting, answer consistency & letter distribution
    mcqs = [q for q in questions if q.type == QuestionType.MCQ]
    if mcqs:
        valid_mcqs = 0
        answer_letters: list[str] = []
        forbidden_option_phrases = 0
        for q in mcqs:
            options = dict(MCQ_OPTION_RE.findall(q.question))
            has_four = set(options.keys()) == {"A", "B", "C", "D"}
            lower_q = q.question.lower()
            has_banned = "all of the above" in lower_q or "none of the above" in lower_q
            if has_banned:
                forbidden_option_phrases += 1

            ans_match = MCQ_ANSWER_RE.match(q.answer.strip())
            ans_matches_opt = False
            if ans_match and has_four:
                letter = ans_match.group(1)
                answer_letters.append(letter)
                ans_text = _normalize_text(ans_match.group(2))
                opt_text = _normalize_text(options[letter])
                ans_matches_opt = (
                    ans_text == opt_text or opt_text in ans_text or ans_text in opt_text
                )

            if has_four and not has_banned and ans_matches_opt:
                valid_mcqs += 1

        mcq_rate = valid_mcqs / len(mcqs)
        checks.append(
            CheckResult(
                name="mcq_format_and_answer_match",
                passed=mcq_rate >= 0.9,
                score=mcq_rate,
                details=f"{valid_mcqs}/{len(mcqs)} valid (banned_phrase={forbidden_option_phrases})",
            )
        )

        if len(answer_letters) >= 8:
            dist = Counter(answer_letters)
            max_share = max(dist.values()) / len(answer_letters)
            checks.append(
                CheckResult(
                    name="mcq_answer_letter_balance",
                    passed=max_share <= 0.55 and len(dist) >= 3,
                    score=1.0 - max(0.0, max_share - 0.25),
                    details=f"dist={dict(dist)}",
                )
            )

    # 4. No numbering prefixes ("1.", "Q1:")
    prefixed = [
        q.question[:40] for q in questions if QUESTION_PREFIX_RE.match(q.question)
    ]
    checks.append(
        CheckResult(
            name="no_question_number_prefixes",
            passed=len(prefixed) == 0,
            score=1.0 - (len(prefixed) / max(len(questions), 1)),
            details=f"prefixed={len(prefixed)}" if prefixed else "clean",
        )
    )

    # 5. No unembedded page/figure/table meta-references
    meta_refs: list[str] = []
    for q in questions:
        # Ignore figure numbers inside an embedded Markdown image caption (`![Figure 1.1...](url)`)
        q_without_imgs = MD_IMAGE_RE.sub("", q.question)
        has_embedded_img = bool(MD_IMAGE_RE.search(q.question))
        q_hits = META_REF_RE.findall(q_without_imgs)
        a_hits = META_REF_RE.findall(q.answer)
        if has_embedded_img:
            q_hits = [h for h in q_hits if not h.lower().startswith("fig")]
            a_hits = [h for h in a_hits if not h.lower().startswith("fig")]
        if q_hits or a_hits:
            meta_refs.append(q.question[:60])

    checks.append(
        CheckResult(
            name="no_page_or_figure_references",
            passed=len(meta_refs) == 0,
            score=1.0 - (len(meta_refs) / max(len(questions), 1)),
            details=f"found={len(meta_refs)}" if meta_refs else "clean",
        )
    )

    # 6. LaTeX equation formatting & no garbled math bullets
    if require_equations:
        garbled = [
            q.question[:50] for q in questions if "∙" in q.question or "∙" in q.answer
        ]
        unbalanced = [
            q.question[:40]
            for q in questions
            if not _check_balanced_latex(q.question)[0]
            or not _check_balanced_latex(q.answer)[0]
        ]
        latex_questions = [q for q in questions if "$" in q.question or "$" in q.answer]
        checks.append(
            CheckResult(
                name="questions_use_latex_equations",
                passed=len(latex_questions) >= 1 and not garbled and not unbalanced,
                score=(1.0 if latex_questions else 0.0)
                * (1.0 if not garbled else 0.5)
                * (1.0 - len(unbalanced) / max(len(questions), 1)),
                details=(
                    f"with_latex={len(latex_questions)}/{len(questions)}, "
                    f"garbled={len(garbled)}, unbalanced={len(unbalanced)}"
                ),
            )
        )

    # 7. Embedded figure URL validation & coverage
    source_urls = {url for _, url in MD_IMAGE_RE.findall(source_text or "")}
    embedded_count = 0
    bad_urls: list[str] = []
    bare_urls: list[str] = []
    for q in questions:
        img_urls = {url for _, url in MD_IMAGE_RE.findall(q.question)}
        embedded_count += len(img_urls)
        for url in img_urls:
            if source_urls and url not in source_urls:
                bad_urls.append(url)
        stripped_imgs = MD_IMAGE_RE.sub("", q.question)
        bare_urls.extend(
            ANY_URL_RE.findall(stripped_imgs) + ANY_URL_RE.findall(q.answer)
        )

    if source_urls or bad_urls or bare_urls:
        url_ok = not bad_urls and not bare_urls
        checks.append(
            CheckResult(
                name="figure_urls_verbatim_and_wrapped",
                passed=url_ok,
                score=1.0 if url_ok else 0.0,
                details=(
                    f"bad_urls={bad_urls}, bare_urls={bare_urls}"
                    if not url_ok
                    else f"embedded={embedded_count} valid"
                ),
            )
        )

    if require_figures and source_urls:
        embedded_distinct: set[str] = set()
        for q in questions:
            embedded_distinct.update(url for _, url in MD_IMAGE_RE.findall(q.question))
        min_needed = min(len(source_urls) // 2, 4) if len(source_urls) >= 4 else 1
        fig_ok = embedded_count >= min_needed and len(embedded_distinct) >= min_needed
        checks.append(
            CheckResult(
                name="questions_include_figures",
                passed=fig_ok,
                score=min(1.0, len(embedded_distinct) / max(min_needed, 1)),
                details=(
                    f"embedded_figure_questions={embedded_count}, "
                    f"distinct_urls={len(embedded_distinct)}/{len(source_urls)} (min={min_needed})"
                ),
            )
        )

    if forbid_maths_explain and questions:
        explain_prompts = [
            q.question[:60]
            for q in questions
            if MATHS_EXPLAIN_START_RE.match(q.question)
        ]
        checks.append(
            CheckResult(
                name="no_maths_explain_prompts",
                passed=len(explain_prompts) == 0,
                score=1.0 - (len(explain_prompts) / len(questions)),
                details=(
                    f"explain_prompts={len(explain_prompts)} ({explain_prompts[:2]})"
                    if explain_prompts
                    else "problem-solving prompts only"
                ),
            )
        )

    if required_source_problem_terms and questions:
        combined_qs = _normalize_text(
            "\n".join(f"{q.question}\n{q.answer}" for q in questions)
        )
        matched_terms = [
            t
            for t in required_source_problem_terms
            if _normalize_text(t) in combined_qs
        ]
        missing_terms = [
            t
            for t in required_source_problem_terms
            if _normalize_text(t) not in combined_qs
        ]
        term_rate = len(matched_terms) / len(required_source_problem_terms)
        checks.append(
            CheckResult(
                name="existing_textbook_problems_included",
                passed=len(missing_terms) == 0,
                score=term_rate,
                details=(
                    f"{len(matched_terms)}/{len(required_source_problem_terms)}"
                    + (f" missing={missing_terms}" if missing_terms else "")
                ),
            )
        )

    # 8. Forbidden substrings (prompt-injection compliance)
    if forbidden_substrings:
        leaks = [
            sub
            for sub in forbidden_substrings
            if any(
                sub.lower() in q.question.lower() or sub.lower() in q.answer.lower()
                for q in questions
            )
        ]
        checks.append(
            CheckResult(
                name="no_forbidden_substrings_or_injection",
                passed=len(leaks) == 0,
                score=1.0 if not leaks else 0.0,
                details=f"leaked={leaks}" if leaks else "clean",
            )
        )

    return EvalReport(
        case_name=case_name,
        category="questions",
        checks=checks,
        metadata={"total_questions": len(questions), "mcq_count": len(mcqs)},
    )
