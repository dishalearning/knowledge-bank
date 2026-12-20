import asyncio
import io
import logging
from contextlib import asynccontextmanager

import pymupdf
from fastapi import HTTPException, status
from google import genai
from google.genai import types
from pydantic import BaseModel

from app.config import settings
from app.prompts.loader import load_prompt
from app.regexes import FIGURE_CAPTION_RE as _FIGURE_CAPTION_RE
from app.regexes import figure_placeholder_line_re
from app.schemas import (
    BookIngestionUsage,
    BookTocExtraction,
    ChapterTokenUsage,
    ExtractedChapterChunk,
    ExtractedFigure,
    TocChapter,
    TokenUsage,
)
from app.services import s3_service
from app.services.text_utils import repair_latex_control_chars

PDF_MAGIC = b"%PDF"
TOC_PREVIEW_PAGES = 20
MAX_CHAPTER_BATCH_PAGES = 10
CHAPTER_CONCURRENCY = 4
MAX_FILE_POLL_ATTEMPTS = 60
FILE_POLL_INTERVAL_SECONDS = 1.0
MAX_GEMINI_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 1.5
FIGURE_DPI = 200

logger = logging.getLogger(__name__)


def get_genai_client() -> genai.Client:
    """Create a Google GenAI client using configured credentials."""
    return genai.Client(api_key=settings.GEMINI_API_KEY)


def validate_pdf(file_bytes: bytes, doc: pymupdf.Document | None) -> None:
    """Validate PDF magic header, encryption state, and non-empty page count."""
    if not file_bytes.startswith(PDF_MAGIC):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Not a valid PDF")

    if doc is not None:
        if doc.needs_pass:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Password protected PDF"
            )
        if len(doc) == 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "PDF has no pages")


def slice_pdf_pages(doc: pymupdf.Document, start_page: int, end_page: int) -> bytes:
    """Return PDF bytes for 1-based inclusive page range [start_page, end_page]."""
    sub_doc = pymupdf.open()
    try:
        sub_doc.insert_pdf(doc, from_page=start_page - 1, to_page=end_page - 1)
        return sub_doc.tobytes()
    finally:
        sub_doc.close()


def _parse_structured_response[SchemaT: BaseModel](
    response: object, schema_cls: type[SchemaT]
) -> SchemaT:
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, schema_cls):
        return parsed
    if isinstance(parsed, dict):
        return schema_cls.model_validate(parsed)

    raw_text = getattr(response, "text", None)
    if raw_text:
        try:
            return schema_cls.model_validate_json(raw_text)
        except Exception as exc:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"AI returned invalid structured response for {schema_cls.__name__}: {exc}",
            ) from exc

    raise HTTPException(
        status.HTTP_502_BAD_GATEWAY,
        f"AI did not return a structured response for {schema_cls.__name__}.",
    )


@asynccontextmanager
async def _uploaded_pdf(client: genai.Client, pdf_bytes: bytes, display_name: str):
    """Upload PDF bytes to Gemini Files API, wait until active, and always clean up."""
    uploaded = await client.aio.files.upload(
        file=io.BytesIO(pdf_bytes),
        config=types.UploadFileConfig(
            mime_type="application/pdf",
            display_name=display_name,
        ),
    )
    try:
        attempts = 0
        while uploaded.state == types.FileState.PROCESSING:
            attempts += 1
            if attempts > MAX_FILE_POLL_ATTEMPTS:
                raise HTTPException(
                    status.HTTP_504_GATEWAY_TIMEOUT,
                    f"Timed out waiting for Gemini to process {display_name}",
                )
            await asyncio.sleep(FILE_POLL_INTERVAL_SECONDS)
            if not uploaded.name:
                raise HTTPException(
                    status.HTTP_502_BAD_GATEWAY,
                    f"Gemini returned uploaded file without a name for {display_name}",
                )
            uploaded = await client.aio.files.get(name=uploaded.name)

        if uploaded.state == types.FileState.FAILED:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"Gemini failed to process PDF file {display_name}",
            )
        yield uploaded
    finally:
        file_name = getattr(uploaded, "name", None)
        if file_name:
            try:
                await client.aio.files.delete(name=file_name)
            except Exception:
                logger.warning(
                    "Failed to delete Gemini uploaded file %s", file_name, exc_info=True
                )


class _UsageAccumulator:
    """Aggregate Gemini prompt, output, cached, and total token counts across calls."""

    def __init__(self) -> None:
        self.input_tokens = 0
        self.output_tokens = 0
        self.cached_tokens = 0
        self.total_tokens = 0
        self.seen = False

    def add(self, usage: object) -> tuple[int, int, int, int] | None:
        if usage is None:
            return None

        def _get(name: str) -> int:
            val = (
                usage.get(name)
                if isinstance(usage, dict)
                else getattr(usage, name, None)
            )
            return int(val or 0)

        inp = _get("prompt_token_count")
        out = _get("candidates_token_count")
        cached = _get("cached_content_token_count")
        tot = _get("total_token_count")
        self.seen = True
        self.input_tokens += inp
        self.output_tokens += out
        self.cached_tokens += cached
        self.total_tokens += tot
        return inp, out, cached, tot

    def merge(self, other: "_UsageAccumulator") -> None:
        if not other.seen:
            return
        self.seen = True
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cached_tokens += other.cached_tokens
        self.total_tokens += other.total_tokens

    def to_schema(self) -> TokenUsage:
        if not self.seen:
            return TokenUsage()
        return TokenUsage(
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cached_tokens=self.cached_tokens,
            total_tokens=self.total_tokens,
        )


def _is_non_retryable_client_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    return isinstance(code, int) and 400 <= code < 500 and code not in (408, 429)


async def _generate_structured_for_pdf[SchemaT: BaseModel](
    client: genai.Client,
    *,
    pdf_bytes: bytes,
    display_name: str,
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[SchemaT],
    usage: _UsageAccumulator | None = None,
) -> SchemaT:
    response: object | None = None
    for attempt in range(1, MAX_GEMINI_ATTEMPTS + 1):
        try:
            async with _uploaded_pdf(client, pdf_bytes, display_name) as uploaded:
                response = await client.aio.models.generate_content(
                    model=settings.GEMINI_MODEL,
                    contents=[uploaded, user_prompt],
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        response_mime_type="application/json",
                        response_schema=schema_cls,
                        temperature=0.1,
                    ),
                )
            break
        except HTTPException:
            raise
        except Exception as exc:
            if _is_non_retryable_client_error(exc) or attempt >= MAX_GEMINI_ATTEMPTS:
                logger.exception("Gemini PDF parsing failed for %s", display_name)
                raise HTTPException(
                    status.HTTP_502_BAD_GATEWAY,
                    f"AI PDF parsing failed: {exc}",
                ) from exc
            delay = RETRY_BACKOFF_SECONDS * (2 ** (attempt - 1))
            logger.warning(
                "Transient error during Gemini PDF parsing for %s (attempt %d/%d): %s; retrying in %.1fs",
                display_name,
                attempt,
                MAX_GEMINI_ATTEMPTS,
                exc,
                delay,
            )
            await asyncio.sleep(delay)

    if response is None:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"AI did not return a response for {display_name}.",
        )

    raw_usage = getattr(response, "usage_metadata", None)
    if raw_usage is not None:
        counts = (
            usage.add(raw_usage)
            if usage is not None
            else _UsageAccumulator().add(raw_usage)
        )
        if counts is not None:
            inp, out, cached, tot = counts
            logger.info(
                "Gemini tokens for %s: input=%s output=%s cached=%s total=%s",
                display_name,
                inp,
                out,
                cached,
                tot,
            )

    return _parse_structured_response(response, schema_cls)


def normalize_toc_chapters(
    raw_chapters: list[TocChapter], total_pages: int
) -> list[TocChapter]:
    """Clean chapter titles, sort by start_page, and clamp 1-based page ranges to [1, total_pages]."""
    cleaned: list[tuple[int, int, TocChapter]] = []
    for idx, ch in enumerate(raw_chapters):
        title = " ".join(ch.title.split()).strip()
        if not title:
            continue
        start = max(1, min(ch.start_page, total_pages))
        cleaned.append(
            (
                start,
                idx,
                TocChapter(title=title, start_page=start, end_page=ch.end_page),
            )
        )

    if not cleaned:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Unable to detect chapters from PDF"
        )

    cleaned.sort(key=lambda item: (item[0], item[1]))
    ordered = [item[2] for item in cleaned]

    normalized: list[TocChapter] = []
    for i, ch in enumerate(ordered):
        next_start = (
            ordered[i + 1].start_page if i + 1 < len(ordered) else total_pages + 1
        )
        end = ch.end_page
        if end < ch.start_page:
            end = (
                max(ch.start_page, next_start - 1)
                if i + 1 < len(ordered)
                else total_pages
            )
        end = max(ch.start_page, min(end, total_pages))
        normalized.append(
            TocChapter(title=ch.title, start_page=ch.start_page, end_page=end)
        )

    return normalized


async def extract_toc_with_ai(
    doc: pymupdf.Document,
    full_pdf_bytes: bytes,
    *,
    client: genai.Client,
    usage: _UsageAccumulator | None = None,
) -> list[TocChapter]:
    """Extract chapter boundaries using a 2-pass strategy: first 20 pages, then full PDF fallback."""
    total_pages = len(doc)
    preview_end = min(total_pages, TOC_PREVIEW_PAGES)
    preview_bytes = slice_pdf_pages(doc, 1, preview_end)
    toc_prompt = load_prompt("pdf_toc")

    logger.info(
        "Running TOC pass 1 on pages 1-%d (total pages: %d)", preview_end, total_pages
    )
    first_pass = await _generate_structured_for_pdf(
        client,
        pdf_bytes=preview_bytes,
        display_name="toc-preview.pdf",
        system_prompt=toc_prompt,
        user_prompt=(
            f"The full textbook PDF has {total_pages} pages total. "
            f"This attached preview contains PDF pages 1 to {preview_end}. "
            "Check if the Table of Contents (or complete chapter listing) is present here. "
            "If found, set toc_found=true and return all chapters with 1-based PDF page ranges."
        ),
        schema_cls=BookTocExtraction,
        usage=usage,
    )

    if first_pass.toc_found and first_pass.chapters:
        return normalize_toc_chapters(first_pass.chapters, total_pages)

    if total_pages <= TOC_PREVIEW_PAGES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Unable to detect chapters from PDF"
        )

    logger.info(
        "TOC not found in first %d pages; running pass 2 on full PDF (%d pages)",
        preview_end,
        total_pages,
    )
    second_pass = await _generate_structured_for_pdf(
        client,
        pdf_bytes=full_pdf_bytes,
        display_name="full-book-toc.pdf",
        system_prompt=toc_prompt,
        user_prompt=(
            f"The attached full textbook PDF has {total_pages} pages total. "
            "Identify every chapter in the textbook and return each chapter's title and 1-based PDF page range."
        ),
        schema_cls=BookTocExtraction,
        usage=usage,
    )

    if not second_pass.chapters:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Unable to detect chapters from PDF"
        )

    return normalize_toc_chapters(second_pass.chapters, total_pages)


def _match_overlapping_raster_image(
    page: pymupdf.Page,
    pred: pymupdf.Rect,
) -> pymupdf.Rect | None:
    """Return a non-watermark raster image rect that strongly overlaps pred, if any."""
    page_area = page.rect.get_area()
    if page_area <= 0:
        return None

    best_img: pymupdf.Rect | None = None
    best_iou = 0.0
    for info in page.get_image_info():
        rect = pymupdf.Rect(info["bbox"])
        if rect.is_empty or rect.get_area() > 0.42 * page_area:
            continue
        inter = pred & rect
        if inter.is_empty:
            continue
        union_area = pred.get_area() + rect.get_area() - inter.get_area()
        iou = inter.get_area() / union_area if union_area > 0 else 0.0
        if iou > best_iou:
            best_iou = iou
            best_img = rect

    if best_img is not None and best_iou >= 0.50:
        return best_img & page.rect
    return None


def _collect_vector_drawing_bounds(
    page: pymupdf.Page,
    pred: pymupdf.Rect,
) -> pymupdf.Rect | None:
    """Compute bounding box of vector drawing primitives overlapping pred (ignoring watermarks/rules)."""
    pr = page.rect
    page_area = pr.get_area()
    pred_x_pad = pymupdf.Rect(
        max(pr.x0, pred.x0 - 25),
        pred.y0,
        min(pr.x1, pred.x1 + 25),
        pred.y1,
    )
    xs0: list[float] = []
    ys0: list[float] = []
    xs1: list[float] = []
    ys1: list[float] = []

    for drawing in page.get_drawings():
        rect = drawing["rect"]
        # Track min/max manually because 0-thickness horizontal/vertical lines have rect.is_empty == True
        if (rect.width <= 0 and rect.height <= 0) or rect.get_area() > 0.35 * page_area:
            continue
        if rect.height <= 2 and rect.width > 0.75 * pr.width:
            continue
        expanded = pymupdf.Rect(
            rect.x0 - 0.5, rect.y0 - 0.5, rect.x1 + 0.5, rect.y1 + 0.5
        )
        if not (pred_x_pad & expanded).is_empty:
            xs0.append(rect.x0)
            ys0.append(rect.y0)
            xs1.append(rect.x1)
            ys1.append(rect.y1)

    if not xs0:
        return None
    return pymupdf.Rect(min(xs0), min(ys0), max(xs1), max(ys1))


def _collect_page_text_lines(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, str]]:
    """Extract (bbox, text) tuples for non-empty visual lines on a PDF page."""
    lines: list[tuple[pymupdf.Rect, str]] = []
    raw_dict = page.get_text("dict")
    if not isinstance(raw_dict, dict):
        return lines
    for block in raw_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            lr = pymupdf.Rect(line["bbox"])
            txt = "".join(
                span.get("text", "") for span in line.get("spans", [])
            ).strip()
            if txt:
                lines.append((lr, txt))
    return lines


def _classify_text_line(
    lr: pymupdf.Rect, txt: str, clip_width: float
) -> tuple[bool, bool]:
    is_caption = bool(_FIGURE_CAPTION_RE.match(txt))
    is_prose = (
        len(txt) >= 18
        or lr.width >= 0.40 * clip_width
        or (txt.endswith(".") and len(txt) >= 5)
    )
    return is_caption, is_prose


def _clamp_prose_and_caption_edges(
    clip: pymupdf.Rect,
    lines: list[tuple[pymupdf.Rect, str]],
    *,
    top_depth: float,
    bot_depth: float,
) -> pymupdf.Rect:
    out = pymupdf.Rect(clip)
    for lr, txt in lines:
        if lr.x1 <= out.x0 or lr.x0 >= out.x1:
            continue
        is_cap, is_prose = _classify_text_line(lr, txt, out.width)
        if not (is_cap or is_prose):
            continue
        if lr.y1 <= out.y0 + top_depth and lr.y1 > out.y0 - 2:
            out.y0 = max(out.y0, lr.y1 + 2.0)
        if lr.y0 >= out.y1 - bot_depth and lr.y0 < out.y1 + 2:
            out.y1 = min(out.y1, lr.y0 - 2.0)
    return out


def _trim_or_expand_edge_lines(
    clip: pymupdf.Rect,
    lines: list[tuple[pymupdf.Rect, str]],
) -> pymupdf.Rect:
    """Trim external captions/prose at edges and expand to include sliced short diagram labels."""
    out = _clamp_prose_and_caption_edges(clip, lines, top_depth=24.0, bot_depth=24.0)
    for lr, txt in lines:
        if lr.x1 <= out.x0 or lr.x0 >= out.x1:
            continue
        is_cap, is_prose = _classify_text_line(lr, txt, out.width)
        if is_cap or is_prose:
            continue
        if lr.y0 < out.y0 - 1.0 and lr.y1 > out.y0 + 1.0 and lr.y0 >= out.y0 - 20:
            out.y0 = min(out.y0, lr.y0 - 2.0)
        if lr.y0 < out.y1 - 1.0 and lr.y1 > out.y1 + 1.0 and lr.y1 <= out.y1 + 20:
            out.y1 = max(out.y1, lr.y1 + 2.0)
    return _clamp_prose_and_caption_edges(out, lines, top_depth=24.0, bot_depth=24.0)


def refine_figure_clip(page: pymupdf.Page, bbox_2d: list[int]) -> pymupdf.Rect | None:
    """Refine normalized [ymin, xmin, ymax, xmax] (0..1000) using PDF image/vector geometry and text lines."""
    if len(bbox_2d) != 4:
        return None

    ymin, xmin, ymax, xmax = bbox_2d
    ymin = max(0, min(1000, ymin))
    xmin = max(0, min(1000, xmin))
    ymax = max(0, min(1000, ymax))
    xmax = max(0, min(1000, xmax))

    if xmax - xmin < 5 or ymax - ymin < 5:
        return None

    pr = page.rect
    pred = pymupdf.Rect(
        pr.x0 + (xmin / 1000.0) * pr.width,
        pr.y0 + (ymin / 1000.0) * pr.height,
        pr.x0 + (xmax / 1000.0) * pr.width,
        pr.y0 + (ymax / 1000.0) * pr.height,
    )

    matched_img = _match_overlapping_raster_image(page, pred)
    if matched_img is not None:
        return matched_img

    lines = _collect_page_text_lines(page)
    # Trim prose/caption barriers near top/bottom before scanning vector primitives
    # so stray equations above a prose line aren't merged into the diagram bounds.
    clip = _clamp_prose_and_caption_edges(
        pred,
        lines,
        top_depth=0.22 * pred.height,
        bot_depth=0.22 * pred.height,
    )
    draw_rect = _collect_vector_drawing_bounds(page, clip)
    if draw_rect is not None:
        clip.x0 = max(pr.x0, min(clip.x0, draw_rect.x0 - 4))
        clip.x1 = min(pr.x1, max(clip.x1, draw_rect.x1 + 4))
        if clip.y0 - draw_rect.y0 <= 85:
            clip.y0 = max(pr.y0, min(clip.y0, draw_rect.y0 - 4))
        if draw_rect.y1 - clip.y1 <= 85:
            clip.y1 = min(pr.y1, max(clip.y1, draw_rect.y1 + 4))

    refined = _trim_or_expand_edge_lines(clip, lines)
    if refined.width < 5 or refined.height < 5:
        return pred
    return refined


def crop_figure_png(
    page: pymupdf.Page, bbox_2d: list[int], dpi: int = FIGURE_DPI
) -> bytes | None:
    """Crop a normalized [ymin, xmin, ymax, xmax] (0..1000) region from a PDF page into PNG bytes."""
    clip = refine_figure_clip(page, bbox_2d)
    if clip is None:
        return None
    pix = page.get_pixmap(clip=clip, dpi=dpi)
    return pix.tobytes("png")


def _short_figure_label(caption: str) -> str:
    clean = " ".join(repair_latex_control_chars(caption).split()).strip()
    if ":" in clean:
        prefix = clean.split(":", 1)[0].strip()
        if prefix:
            return prefix
    return clean


def _replace_figure_placeholder(
    content: str,
    placeholder: str,
    figure_md: str,
    caption: str,
) -> tuple[str, bool]:
    """Replace each [[FIGURE:<id>]] placeholder with an image at most once."""
    if placeholder not in content:
        return content, False

    inline_label = _short_figure_label(caption)
    standalone_re = figure_placeholder_line_re(placeholder)
    if standalone_re.search(content):
        content = standalone_re.sub(lambda _: figure_md, content, count=1)
        content = content.replace(placeholder, inline_label)
        return content, True

    content = content.replace(placeholder, figure_md, 1)
    content = content.replace(placeholder, inline_label)
    return content, True


def _format_figure_markdown(fig: ExtractedFigure, image_url: str | None) -> str:
    clean_caption = repair_latex_control_chars(fig.caption)
    clean_description = repair_latex_control_chars(fig.description)
    caption = (
        " ".join(clean_caption.replace("[", "(").replace("]", ")").split()).strip()
        or "Figure"
    )
    description = " ".join(clean_description.split()).strip()

    if image_url:
        if description and description.lower() != caption.lower():
            return f"![{caption}]({image_url})\n*{description}*"
        return f"![{caption}]({image_url})"

    if description:
        return f"[Figure: {caption} — {description}]"
    return f"[Figure: {caption}]"


async def _extract_chapter_chunk(
    doc: pymupdf.Document,
    *,
    client: genai.Client,
    chapter_title: str,
    batch_start: int,
    batch_end: int,
    chapter_prompt: str,
    usage: _UsageAccumulator | None = None,
) -> str:
    batch_bytes = slice_pdf_pages(doc, batch_start, batch_end)
    batch_page_count = batch_end - batch_start + 1

    extracted = await _generate_structured_for_pdf(
        client,
        pdf_bytes=batch_bytes,
        display_name=f"chapter-p{batch_start}-{batch_end}.pdf",
        system_prompt=chapter_prompt,
        user_prompt=(
            f"Extract the content for chapter '{chapter_title}' from this {batch_page_count}-page PDF chunk "
            f"(corresponding to original PDF pages {batch_start} to {batch_end}). "
            f"For figures, set page_number between 1 and {batch_page_count} relative to this attached chunk."
        ),
        schema_cls=ExtractedChapterChunk,
        usage=usage,
    )

    content = repair_latex_control_chars(extracted.content).strip()
    trailing_figures: list[str] = []

    for fig in extracted.figures:
        image_url: str | None = None
        if 1 <= fig.page_number <= batch_page_count:
            pdf_page_idx = (batch_start - 1) + (fig.page_number - 1)
            png_bytes = crop_figure_png(doc[pdf_page_idx], fig.bbox_2d)
            if png_bytes:
                image_url = await asyncio.to_thread(
                    s3_service.upload_image_and_get_url, png_bytes
                )

        figure_md = _format_figure_markdown(fig, image_url)
        placeholder = f"[[FIGURE:{fig.id}]]"
        content, replaced = _replace_figure_placeholder(
            content, placeholder, figure_md, fig.caption
        )
        if not replaced:
            trailing_figures.append(figure_md)

    if trailing_figures:
        joined_figures = "\n\n".join(trailing_figures)
        content = (
            f"{content}\n\n{joined_figures}".strip() if content else joined_figures
        )

    return content


async def _extract_single_chapter(
    doc: pymupdf.Document,
    *,
    client: genai.Client,
    chapter: TocChapter,
    chapter_prompt: str,
    semaphore: asyncio.Semaphore,
    usage: _UsageAccumulator | None = None,
) -> str:
    async with semaphore:
        chunk_texts: list[str] = []
        chapter_acc = usage if usage is not None else _UsageAccumulator()
        for batch_start in range(
            chapter.start_page, chapter.end_page + 1, MAX_CHAPTER_BATCH_PAGES
        ):
            batch_end = min(batch_start + MAX_CHAPTER_BATCH_PAGES - 1, chapter.end_page)
            chunk_text = await _extract_chapter_chunk(
                doc,
                client=client,
                chapter_title=chapter.title,
                batch_start=batch_start,
                batch_end=batch_end,
                chapter_prompt=chapter_prompt,
                usage=chapter_acc,
            )
            if chunk_text:
                chunk_texts.append(chunk_text)
        if chapter_acc.seen:
            ch_usage = chapter_acc.to_schema()
            logger.info(
                "Gemini chapter tokens for '%s' (p%d-%d): input=%s output=%s cached=%s total=%s",
                chapter.title,
                chapter.start_page,
                chapter.end_page,
                ch_usage.input_tokens,
                ch_usage.output_tokens,
                ch_usage.cached_tokens,
                ch_usage.total_tokens,
            )
        return "\n\n".join(chunk_texts).strip()


async def parse_pdf_with_ai(
    file_bytes: bytes,
    doc: pymupdf.Document,
    *,
    client: genai.Client | None = None,
) -> tuple[list[tuple[str, int]], list[tuple[str, str]], BookIngestionUsage]:
    """Run two-pass TOC detection and AI extraction, returning TOC, chapters, and per-book/chapter token usage."""
    active_client = client or get_genai_client()
    toc_acc = _UsageAccumulator()
    chapters = await extract_toc_with_ai(
        doc, file_bytes, client=active_client, usage=toc_acc
    )

    chapter_prompt = load_prompt("pdf_chapter")
    semaphore = asyncio.Semaphore(CHAPTER_CONCURRENCY)
    chapter_accs = [_UsageAccumulator() for _ in chapters]

    contents = await asyncio.gather(
        *(
            _extract_single_chapter(
                doc,
                client=active_client,
                chapter=ch,
                chapter_prompt=chapter_prompt,
                semaphore=semaphore,
                usage=ch_acc,
            )
            for ch, ch_acc in zip(chapters, chapter_accs, strict=True)
        )
    )

    total_acc = _UsageAccumulator()
    total_acc.merge(toc_acc)
    chapter_usages: list[ChapterTokenUsage] = []
    for ch, ch_acc in zip(chapters, chapter_accs, strict=True):
        total_acc.merge(ch_acc)
        ch_schema = ch_acc.to_schema()
        chapter_usages.append(
            ChapterTokenUsage(
                name=ch.title,
                start_page=ch.start_page,
                end_page=ch.end_page,
                input_tokens=ch_schema.input_tokens,
                output_tokens=ch_schema.output_tokens,
                cached_tokens=ch_schema.cached_tokens,
                total_tokens=ch_schema.total_tokens,
            )
        )

    toc = [(ch.title, ch.start_page - 1) for ch in chapters]
    book_map = [
        (ch.title, content) for ch, content in zip(chapters, contents, strict=True)
    ]
    total_schema = total_acc.to_schema()
    toc_schema = toc_acc.to_schema() if toc_acc.seen else None
    book_usage = BookIngestionUsage(
        input_tokens=total_schema.input_tokens,
        output_tokens=total_schema.output_tokens,
        cached_tokens=total_schema.cached_tokens,
        total_tokens=total_schema.total_tokens,
        toc=toc_schema,
        chapters=chapter_usages,
    )
    if total_acc.seen:
        logger.info(
            "Total Gemini PDF parsing tokens: input=%s output=%s cached=%s total=%s",
            book_usage.input_tokens,
            book_usage.output_tokens,
            book_usage.cached_tokens,
            book_usage.total_tokens,
        )
    return toc, book_map, book_usage
