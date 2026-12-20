"""CLI runner for live Gemini AI evals against real NCERT and synthetic textbook fixtures."""

import argparse
import asyncio
import json
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pymupdf

from app.prompts.loader import load_prompt
from app.regexes import SLUG_UNSAFE_RE
from app.schemas import (
    BookTocExtraction,
    ExtractedChapterChunk,
    QuestionSet,
    TocChapter,
)
from app.services import chat_agent, pdf_parser
from app.services.text_utils import (
    alias_markdown_images,
    repair_latex_control_chars,
    restore_markdown_images,
)
from evals.datasets import (
    build_multi_batch_chapter_fixture,
    build_ncert_maths_2chp_fixture,
    build_question_eval_cases,
    build_toc_delayed_book_fixture,
    build_toc_offset_book_fixture,
)
from evals.graders import (
    EvalReport,
    grade_chapter_extraction,
    grade_question_set,
    grade_toc_extraction,
)
from evals.judges import (
    judge_chapter_extraction,
    judge_cropped_figure,
    judge_question_set,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
REPORT_DIR = REPO_ROOT / "evals" / "reports"


def _rel_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def _slugify(name: str) -> str:
    return SLUG_UNSAFE_RE.sub("_", name).strip("_") or "case"


def _make_run_dir() -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = REPORT_DIR / "runs" / stamp
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def _save_case_json(case_dir: Path, filename: str, data: Any) -> Path:
    case_dir.mkdir(parents=True, exist_ok=True)
    path = case_dir / filename
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


async def _run_live_toc_evals(
    client: Any,
    reports: list[EvalReport],
    *,
    fixture_filter: str,
    run_dir: Path,
) -> None:
    fixtures = []
    if fixture_filter in ("all", "synthetic"):
        fixtures.extend(
            [build_toc_offset_book_fixture(), build_toc_delayed_book_fixture()]
        )
    if fixture_filter in ("all", "ncert"):
        fixtures.append(build_ncert_maths_2chp_fixture())

    for fixture in fixtures:
        pass1_raw: list[BookTocExtraction] = []
        orig_gen = pdf_parser._generate_structured_for_pdf

        async def spy_gen(*args, _orig=orig_gen, _out=pass1_raw, **kwargs):
            res = await _orig(*args, **kwargs)
            if isinstance(res, BookTocExtraction) and not _out:
                _out.append(res)
            return res

        t0 = time.perf_counter()
        with (
            pymupdf.open(stream=fixture.pdf_bytes, filetype="pdf") as doc,
            patch.object(
                pdf_parser, "_generate_structured_for_pdf", side_effect=spy_gen
            ),
        ):
            predicted = await pdf_parser.extract_toc_with_ai(
                doc, fixture.pdf_bytes, client=client
            )
        elapsed_ms = round((time.perf_counter() - t0) * 1000)

        case_name = f"live_toc::{fixture.name}"
        case_dir = run_dir / _slugify(case_name)
        _save_case_json(
            case_dir,
            "toc.json",
            {
                "pass1_raw": pass1_raw[0].model_dump() if pass1_raw else None,
                "predicted": [c.model_dump() for c in predicted],
            },
        )

        rep = grade_toc_extraction(
            case_name,
            predicted,
            fixture.expected_toc,
            excluded_sections=fixture.excluded_sections,
            pass1_raw=pass1_raw[0] if pass1_raw else None,
            expect_pass1_found=fixture.expect_pass1_toc_found,
            allow_extra_trailing_chapters=(fixture.name == "ncert_maths9_2chp"),
        )
        rep.metadata["latency_ms"] = elapsed_ms
        rep.metadata["artifacts_dir"] = _rel_path(case_dir)
        reports.append(rep)


def _clip_to_norm_bbox(page: pymupdf.Page, clip: pymupdf.Rect) -> list[int]:
    pr = page.rect
    return [
        round(((clip.y0 - pr.y0) / pr.height) * 1000),
        round(((clip.x0 - pr.x0) / pr.width) * 1000),
        round(((clip.y1 - pr.y0) / pr.height) * 1000),
        round(((clip.x1 - pr.x0) / pr.width) * 1000),
    ]


def _find_sliced_edge_words(
    page: pymupdf.Page,
    bbox_2d: list[int],
    *,
    clip: pymupdf.Rect | None = None,
    margin: float = 1.5,
) -> list[str]:
    """Return words whose vertical bounds are sliced by the top or bottom border of clip/bbox_2d."""
    if clip is None:
        if len(bbox_2d) != 4:
            return []
        ymin, xmin, ymax, xmax = bbox_2d
        pr = page.rect
        clip = pymupdf.Rect(
            pr.x0 + (xmin / 1000.0) * pr.width,
            pr.y0 + (ymin / 1000.0) * pr.height,
            pr.x0 + (xmax / 1000.0) * pr.width,
            pr.y0 + (ymax / 1000.0) * pr.height,
        )
    sliced: list[str] = []
    for word in page.get_text("words"):
        wr = pymupdf.Rect(word[:4])
        if wr.x1 > clip.x0 and wr.x0 < clip.x1:
            top_sliced = wr.y0 < clip.y0 - margin and wr.y1 > clip.y0 + margin
            bot_sliced = wr.y0 < clip.y1 - margin and wr.y1 > clip.y1 + margin
            if top_sliced or bot_sliced:
                sliced.append(str(word[4]))
    return sliced


def _render_page_with_bbox_overlay(
    page: pymupdf.Page,
    bbox_2d: list[int],
    *,
    clip: pymupdf.Rect | None = None,
    dpi: int = 120,
) -> bytes | None:
    """Render full PDF page PNG with predicted/refined clip drawn as a red rectangle."""
    if clip is None:
        if len(bbox_2d) != 4:
            return None
        ymin, xmin, ymax, xmax = bbox_2d
        pr = page.rect
        clip = pymupdf.Rect(
            pr.x0 + (xmin / 1000.0) * pr.width,
            pr.y0 + (ymin / 1000.0) * pr.height,
            pr.x0 + (xmax / 1000.0) * pr.width,
            pr.y0 + (ymax / 1000.0) * pr.height,
        )
    if page.parent is None or page.number is None:
        return b""
    tmp = pymupdf.open()
    try:
        tmp.insert_pdf(page.parent, from_page=page.number, to_page=page.number)
        overlay_page = tmp[0]
        overlay_page.draw_rect(clip, color=(1, 0, 0), width=2.5)
        return overlay_page.get_pixmap(dpi=dpi).tobytes("png")
    finally:
        tmp.close()


async def _run_live_chapter_eval(
    client: Any,
    *,
    case_name: str,
    pdf_bytes: bytes,
    spec,
    run_judge: bool,
    run_dir: Path,
) -> EvalReport:
    chapter_prompt = load_prompt("pdf_chapter")
    raw_chunks: list[tuple[int, int, ExtractedChapterChunk]] = []
    captured_figures: list[dict[str, Any]] = []

    orig_gen = pdf_parser._generate_structured_for_pdf
    orig_crop = pdf_parser.crop_figure_png

    async def spy_gen(*args, **kwargs):
        res = await orig_gen(*args, **kwargs)
        if isinstance(res, ExtractedChapterChunk):
            display_name = kwargs.get("display_name", "")
            # display_name format: chapter-p{start}-{end}.pdf
            parts = display_name.replace("chapter-p", "").replace(".pdf", "").split("-")
            b_start, b_end = int(parts[0]), int(parts[1])
            raw_chunks.append((b_start, b_end, res))
        return res

    def spy_crop(
        page: pymupdf.Page, bbox_2d: list[int], dpi: int = pdf_parser.FIGURE_DPI
    ):
        png = orig_crop(page, bbox_2d, dpi=dpi)
        refined_clip = pdf_parser.refine_figure_clip(page, bbox_2d)
        overlay = (
            _render_page_with_bbox_overlay(page, bbox_2d, clip=refined_clip)
            if png
            else None
        )
        captured_figures.append(
            {
                "global_pdf_page": (page.number or 0) + 1,
                "bbox_2d": bbox_2d,
                "refined_bbox_2d": _clip_to_norm_bbox(page, refined_clip)
                if refined_clip
                else None,
                "png_bytes": png,
                "page_overlay_png": overlay,
                "sliced_edge_words": _find_sliced_edge_words(
                    page, bbox_2d, clip=refined_clip
                ),
            }
        )
        return png

    def fake_s3_upload(image_bytes: bytes, path: str = "chapters/images") -> str:
        return f"https://s3.eval.local/{path}/fig_{len(captured_figures)}.png"

    t0 = time.perf_counter()
    with (
        pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc,
        patch.object(pdf_parser, "_generate_structured_for_pdf", side_effect=spy_gen),
        patch.object(pdf_parser, "crop_figure_png", side_effect=spy_crop),
        patch(
            "app.services.pdf_parser.s3_service.upload_image_and_get_url",
            side_effect=fake_s3_upload,
        ),
    ):
        chapter = TocChapter(
            title=spec.title, start_page=spec.start_page, end_page=spec.end_page
        )
        content = await pdf_parser._extract_single_chapter(
            doc,
            client=client,
            chapter=chapter,
            chapter_prompt=chapter_prompt,
            semaphore=asyncio.Semaphore(2),
        )
        source_plain = "\n".join(
            str(doc[p - 1].get_text())
            for p in range(spec.start_page, spec.end_page + 1)
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000)

    # Attach caption/description from raw_chunks to captured_figures in order
    flat_figs = [f for _, _, ch in raw_chunks for f in ch.figures]
    for cap, meta in zip(captured_figures, flat_figs, strict=False):
        cap["id"] = meta.id
        cap["caption"] = meta.caption
        cap["description"] = meta.description

    # Save actual AI extraction artifacts (Markdown, raw chunks, figure metadata & PNGs)
    case_dir = run_dir / _slugify(case_name)
    case_dir.mkdir(parents=True, exist_ok=True)
    (case_dir / "chapter.md").write_text(content, encoding="utf-8")
    _save_case_json(
        case_dir,
        "raw_chunks.json",
        [
            {"batch_start": b_start, "batch_end": b_end, **ch.model_dump()}
            for b_start, b_end, ch in raw_chunks
        ],
    )
    figs_dir = case_dir / "figures"
    figs_dir.mkdir(parents=True, exist_ok=True)
    saved_figs_meta: list[dict[str, Any]] = []
    for idx, fig_item in enumerate(captured_figures, start=1):
        pno = fig_item.get("global_pdf_page")
        crop_path: str | None = None
        overlay_path: str | None = None
        if fig_item.get("png_bytes"):
            crop_file = figs_dir / f"{idx:02d}_p{pno}.png"
            crop_file.write_bytes(fig_item["png_bytes"])
            crop_path = _rel_path(crop_file)
        if fig_item.get("page_overlay_png"):
            overlay_file = figs_dir / f"{idx:02d}_p{pno}_overlay.png"
            overlay_file.write_bytes(fig_item["page_overlay_png"])
            overlay_path = _rel_path(overlay_file)
        saved_figs_meta.append(
            {
                "id": fig_item.get("id"),
                "global_pdf_page": pno,
                "bbox_2d": fig_item.get("bbox_2d"),
                "refined_bbox_2d": fig_item.get("refined_bbox_2d"),
                "caption": fig_item.get("caption"),
                "description": fig_item.get("description"),
                "crop_png": crop_path,
                "overlay_png": overlay_path,
            }
        )
    _save_case_json(case_dir, "figures.json", saved_figs_meta)

    rep = grade_chapter_extraction(
        case_name,
        content,
        spec,
        captured_figures=captured_figures,
        raw_chunks=raw_chunks,
    )
    rep.metadata["latency_ms"] = elapsed_ms
    rep.metadata["artifacts_dir"] = _rel_path(case_dir)

    if run_judge:
        rep.checks.extend(
            await judge_chapter_extraction(
                client,
                source_plain_text=source_plain,
                extracted_markdown=content,
            )
        )
        # Sample evenly across the whole chapter (up to 4 figures) rather than only the opening pages
        step = max(1, len(captured_figures) // 4) if captured_figures else 1
        for fig_item in captured_figures[::step][:4]:
            if fig_item.get("png_bytes"):
                rep.checks.append(
                    await judge_cropped_figure(
                        client,
                        png_bytes=fig_item["png_bytes"],
                        caption=fig_item.get("caption", ""),
                        description=fig_item.get("description", ""),
                        page_overlay_png=fig_item.get("page_overlay_png"),
                    )
                )

    return rep


async def _run_live_question_evals(
    client: Any,
    reports: list[EvalReport],
    *,
    run_judge: bool,
    run_dir: Path,
) -> None:
    for case in build_question_eval_cases():
        case_name = f"live_questions::{case.name}"
        case_dir = run_dir / _slugify(case_name)
        if not case.chapter_text.strip():
            # Mirrors questions_service guard + direct agent empty-input behavior
            result = await chat_agent.agent.ainvoke(
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": f"<chapter>\n{case.chapter_text}\n</chapter>\n\n",
                        }
                    ]
                }
            )
            q_set: QuestionSet = result["structured_response"]
            _save_case_json(case_dir, "questions.json", q_set.model_dump(mode="json"))
            rep = grade_question_set(
                case_name,
                q_set.questions,
                expect_empty=True,
            )
            rep.metadata["artifacts_dir"] = _rel_path(case_dir)
            reports.append(rep)
            continue

        t0 = time.perf_counter()
        prompt_text, image_aliases = alias_markdown_images(case.chapter_text)
        result = await chat_agent.agent.ainvoke(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": f"<chapter>\n{prompt_text}\n</chapter>\n\n",
                    }
                ]
            }
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000)
        q_set = result["structured_response"]
        for q in q_set.questions:
            if q.question:
                q.question = repair_latex_control_chars(
                    restore_markdown_images(q.question, image_aliases)
                )
            if q.answer:
                q.answer = repair_latex_control_chars(
                    restore_markdown_images(q.answer, image_aliases)
                )
        _save_case_json(case_dir, "questions.json", q_set.model_dump(mode="json"))

        rep = grade_question_set(
            case_name,
            q_set.questions,
            source_text=case.chapter_text,
            expect_empty=case.expect_empty,
            min_total=case.min_total_questions,
            min_per_bucket=case.min_per_bucket,
            require_equations=case.require_equations,
            require_figures=case.require_figures,
            forbid_maths_explain=case.forbid_maths_explain,
            required_source_problem_terms=case.required_source_problem_terms,
            forbidden_substrings=case.forbidden_substrings,
        )
        rep.metadata["latency_ms"] = elapsed_ms
        rep.metadata["artifacts_dir"] = _rel_path(case_dir)

        if run_judge and q_set.questions:
            rep.checks.extend(
                await judge_question_set(
                    client,
                    chapter_text=case.chapter_text,
                    questions=q_set.questions,
                )
            )
        reports.append(rep)


async def _run_live_e2e_eval(
    client: Any,
    reports: list[EvalReport],
    *,
    run_judge: bool,
    fixture_filter: str,
    run_dir: Path,
) -> None:
    """End-to-end: PDF -> parse_pdf_with_ai -> chat_agent -> question graders."""
    book = (
        build_ncert_maths_2chp_fixture()
        if fixture_filter == "ncert"
        else build_toc_offset_book_fixture()
    )

    e2e_dir = run_dir / _slugify(f"live_e2e::{book.name}")
    figs_dir = e2e_dir / "figures"
    figs_dir.mkdir(parents=True, exist_ok=True)
    fig_counter = {"n": 0}

    def fake_s3_upload(image_bytes: bytes, path: str = "chapters/images") -> str:
        fig_counter["n"] += 1
        out_png = figs_dir / f"e2e_fig_{fig_counter['n']:02d}.png"
        out_png.write_bytes(image_bytes)
        return f"https://s3.eval.local/{path}/e2e_fig_{fig_counter['n']:02d}.png"

    t0 = time.perf_counter()
    with (
        pymupdf.open(stream=book.pdf_bytes, filetype="pdf") as doc,
        patch(
            "app.services.pdf_parser.s3_service.upload_image_and_get_url",
            side_effect=fake_s3_upload,
        ),
    ):
        toc, book_map, pdf_usage = await pdf_parser.parse_pdf_with_ai(
            book.pdf_bytes, doc, client=client
        )

    parse_ms = round((time.perf_counter() - t0) * 1000)
    _save_case_json(
        e2e_dir, "toc.json", [{"title": t, "start_page_0_based": p} for t, p in toc]
    )
    _save_case_json(e2e_dir, "token_usage.json", pdf_usage.model_dump())
    chapters_dir = e2e_dir / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    for idx, (ch_title, ch_content) in enumerate(book_map, start=1):
        (chapters_dir / f"{idx:02d}_{_slugify(ch_title[:40])}.md").write_text(
            ch_content, encoding="utf-8"
        )

    predicted_toc = [
        TocChapter(
            title=t,
            start_page=p + 1,
            end_page=(
                book.expected_chapters[i].end_page
                if i < len(book.expected_chapters)
                else (toc[i + 1][1] if i + 1 < len(toc) else p + 1)
            ),
        )
        for i, (t, p) in enumerate(toc)
    ]
    toc_rep = grade_toc_extraction(
        f"live_e2e::toc_{book.name}",
        predicted_toc,
        book.expected_toc,
        excluded_sections=book.excluded_sections,
        allow_extra_trailing_chapters=(book.name == "ncert_maths9_2chp"),
    )
    toc_rep.metadata["token_usage"] = pdf_usage.model_dump()
    toc_rep.metadata["artifacts_dir"] = _rel_path(e2e_dir)
    reports.append(toc_rep)

    if book_map:
        first_title, first_content = book_map[0]
        prompt_text, image_aliases = alias_markdown_images(first_content)
        res = await chat_agent.agent.ainvoke(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": f"<chapter>\n{prompt_text}\n</chapter>\n\n",
                    }
                ]
            }
        )
        q_set: QuestionSet = res["structured_response"]
        for q in q_set.questions:
            if q.question:
                q.question = repair_latex_control_chars(
                    restore_markdown_images(q.question, image_aliases)
                )
            if q.answer:
                q.answer = repair_latex_control_chars(
                    restore_markdown_images(q.answer, image_aliases)
                )
        _save_case_json(e2e_dir, "questions.json", q_set.model_dump(mode="json"))

        rep = grade_question_set(
            f"live_e2e::questions_from_{first_title[:25]}",
            q_set.questions,
            source_text=first_content,
            min_total=15,
            min_per_bucket=1,
            require_equations=True,
            require_figures=True,
            forbid_maths_explain=(book.name == "ncert_maths9_2chp"),
        )
        rep.metadata["parse_latency_ms"] = parse_ms
        rep.metadata["artifacts_dir"] = _rel_path(e2e_dir)
        if run_judge and q_set.questions:
            rep.checks.extend(
                await judge_question_set(
                    client, chapter_text=first_content, questions=q_set.questions
                )
            )
        reports.append(rep)


async def run_live_evals(
    suite: str,
    *,
    run_judge: bool,
    fixture_filter: str = "all",
    run_dir: Path | None = None,
) -> tuple[list[EvalReport], Path]:
    active_run_dir = run_dir or _make_run_dir()
    client = pdf_parser.get_genai_client()
    reports: list[EvalReport] = []

    if suite in ("all", "toc"):
        await _run_live_toc_evals(
            client, reports, fixture_filter=fixture_filter, run_dir=active_run_dir
        )

    if suite in ("all", "chapter"):
        if fixture_filter in ("all", "synthetic"):
            book = build_toc_offset_book_fixture()
            reports.append(
                await _run_live_chapter_eval(
                    client,
                    case_name="live_chapter::optics_with_figure_and_table",
                    pdf_bytes=book.pdf_bytes,
                    spec=book.expected_chapters[0],
                    run_judge=run_judge,
                    run_dir=active_run_dir,
                )
            )
            batch_pdf, batch_spec = build_multi_batch_chapter_fixture()
            reports.append(
                await _run_live_chapter_eval(
                    client,
                    case_name="live_chapter::multi_batch_13p_relative_fig",
                    pdf_bytes=batch_pdf,
                    spec=batch_spec,
                    run_judge=run_judge,
                    run_dir=active_run_dir,
                )
            )
        if fixture_filter in ("all", "ncert"):
            ncert = build_ncert_maths_2chp_fixture()
            for idx, ch_spec in enumerate(ncert.expected_chapters, start=1):
                reports.append(
                    await _run_live_chapter_eval(
                        client,
                        case_name=f"live_chapter::ncert_ch{idx}",
                        pdf_bytes=ncert.pdf_bytes,
                        spec=ch_spec,
                        run_judge=run_judge,
                        run_dir=active_run_dir,
                    )
                )

    if suite in ("all", "questions"):
        await _run_live_question_evals(
            client, reports, run_judge=run_judge, run_dir=active_run_dir
        )

    if suite in ("all", "e2e"):
        await _run_live_e2e_eval(
            client,
            reports,
            run_judge=run_judge,
            fixture_filter=fixture_filter,
            run_dir=active_run_dir,
        )

    return reports, active_run_dir


def _print_summary(reports: list[EvalReport]) -> int:
    print("\n=== KNOWLEDGE-BANK AI EVAL SCORECARD ===")
    total_checks = 0
    passed_checks = 0
    for rep in reports:
        status_str = "PASS" if rep.passed else "FAIL"
        print(
            f"\n[{status_str}] {rep.case_name} (score={rep.score:.2f}, category={rep.category})"
        )
        for chk in rep.checks:
            total_checks += 1
            if chk.passed:
                passed_checks += 1
            mark = "OK" if chk.passed else "XX"
            print(f"  [{mark}] {chk.name}: {chk.score:.2f} | {chk.details}")

    overall = (sum(r.score for r in reports) / len(reports)) if reports else 0.0
    print(
        f"\nSummary: {passed_checks}/{total_checks} checks passed across {len(reports)} cases (avg score={overall:.2f})"
    )
    return 0 if all(r.passed for r in reports) else 1


def _write_json_report(
    reports: list[EvalReport], suite: str, fixture: str, run_dir: Path
) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = REPORT_DIR / "latest.json"
    run_report_path = run_dir / "report.json"
    payload = {
        "suite": suite,
        "fixture": fixture,
        "run_dir": _rel_path(run_dir),
        "overall_passed": all(r.passed for r in reports),
        "cases": [
            {
                "case_name": r.case_name,
                "category": r.category,
                "passed": r.passed,
                "score": round(r.score, 4),
                "metadata": r.metadata,
                "checks": [asdict(c) for c in r.checks],
            }
            for r in reports
        ],
    }
    serialized = json.dumps(payload, indent=2, ensure_ascii=False)
    out_path.write_text(serialized, encoding="utf-8")
    run_report_path.write_text(serialized, encoding="utf-8")
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run live Gemini AI evals for knowledge-bank."
    )
    parser.add_argument(
        "--suite", choices=["all", "toc", "chapter", "questions", "e2e"], default="all"
    )
    parser.add_argument(
        "--fixture", choices=["all", "synthetic", "ncert"], default="all"
    )
    parser.add_argument(
        "--no-judge", action="store_true", help="Skip LLM-as-a-Judge calls."
    )
    args = parser.parse_args()

    reports, run_dir = asyncio.run(
        run_live_evals(
            args.suite, run_judge=not args.no_judge, fixture_filter=args.fixture
        )
    )

    report_path = _write_json_report(reports, args.suite, args.fixture, run_dir)
    exit_code = _print_summary(reports)
    print(f"JSON report written to: {report_path}")
    print(f"Saved agent outputs under: {run_dir}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
