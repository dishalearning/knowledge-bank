const THEME_KEY = 'kb_theme_v1';
const QB_PAGE_SIZE = 20;

const state = {
  theme: localStorage.getItem(THEME_KEY) === 'dark' ? 'dark' : 'light',
  view: 'bank', // 'bank' | 'upload'
  books: [],
  booksLoading: false,
  booksError: null,
  chaptersByBook: {},
  chaptersLoading: false,
  bankLoading: false,
  bankError: null,
  bankItems: [],
  bankPage: 1,
  openAnswers: {},
  qbFilters: {
    bookId: '',
    chapterId: '',
    difficulty: '',
    type: '',
  },
  generating: false,
  generateError: null,
  failedChapter: null,
  copiedAll: false,
  uploadNotice: '',
  uploadBusy: false,
  uploadSteps: [],
  pickedFile: null,
  readerOpen: false,
  readerChapter: null,
  readerContent: '',
  readerLoading: false,
  readerError: null,
  readerCopied: false,
  generationBatch: [],
  selectedQuestions: {},
  selectedOrder: [],
  exportPickingRandom: false,
  exportBusy: false,
  exportError: null,
  exportResultUrl: null,
  exportCopiedLink: false,
  exportTitleEdited: false,
  exportSubjectEdited: false,
  exportGradeEdited: false,
};

const el = {
  kbRoot: document.getElementById('kbRoot'),
  brandBtn: document.getElementById('brandBtn'),
  tabBankBtn: document.getElementById('tabBankBtn'),
  tabUploadBtn: document.getElementById('tabUploadBtn'),
  themeToggleBtn: document.getElementById('themeToggleBtn'),
  themeMoonIcon: document.getElementById('themeMoonIcon'),
  themeSunIcon: document.getElementById('themeSunIcon'),

  uploadView: document.getElementById('uploadView'),
  ingestForm: document.getElementById('ingestForm'),
  pdfDropzone: document.getElementById('pdfDropzone'),
  pdfFileInput: document.getElementById('pdfFileInput'),
  dropzoneTitle: document.getElementById('dropzoneTitle'),
  dropzoneSub: document.getElementById('dropzoneSub'),
  bookNameInput: document.getElementById('bookNameInput'),
  bookSubjectInput: document.getElementById('bookSubjectInput'),
  bookGradeInput: document.getElementById('bookGradeInput'),
  ingestError: document.getElementById('ingestError'),
  submitIngestBtn: document.getElementById('submitIngestBtn'),
  cancelUploadBtn: document.getElementById('cancelUploadBtn'),
  uploadProgressPanel: document.getElementById('uploadProgressPanel'),
  uploadProgressLabel: document.getElementById('uploadProgressLabel'),
  uploadProgressPercent: document.getElementById('uploadProgressPercent'),
  uploadProgressBar: document.getElementById('uploadProgressBar'),
  uploadProgressFill: document.getElementById('uploadProgressFill'),
  uploadStepsList: document.getElementById('uploadStepsList'),

  bankView: document.getElementById('bankView'),
  filtersPanel: document.getElementById('filtersPanel'),
  filtersStatusBadge: document.getElementById('filtersStatusBadge'),
  qbBookSelect: document.getElementById('qbBookSelect'),
  qbChapterSelect: document.getElementById('qbChapterSelect'),
  readChapterBtn: document.getElementById('readChapterBtn'),
  qbDifficultySelect: document.getElementById('qbDifficultySelect'),
  qbTypeSelect: document.getElementById('qbTypeSelect'),
  qbClearFiltersBtn: document.getElementById('qbClearFiltersBtn'),

  exportPdfPanel: document.getElementById('exportPdfPanel'),
  exportSelectedCount: document.getElementById('exportSelectedCount'),
  randomCountInput: document.getElementById('randomCountInput'),
  pickRandomBtn: document.getElementById('pickRandomBtn'),
  selectVisibleBtn: document.getElementById('selectVisibleBtn'),
  clearSelectedBtn: document.getElementById('clearSelectedBtn'),
  exportTitleInput: document.getElementById('exportTitleInput'),
  exportSubjectInput: document.getElementById('exportSubjectInput'),
  exportGradeInput: document.getElementById('exportGradeInput'),
  exportShowAnswersInput: document.getElementById('exportShowAnswersInput'),
  exportErrorBanner: document.getElementById('exportErrorBanner'),
  exportSuccessBanner: document.getElementById('exportSuccessBanner'),
  exportSuccessText: document.getElementById('exportSuccessText'),
  exportLinkActions: document.getElementById('exportLinkActions'),
  exportPdfLink: document.getElementById('exportPdfLink'),
  copyExportLinkBtn: document.getElementById('copyExportLinkBtn'),
  exportPdfBtn: document.getElementById('exportPdfBtn'),

  booksErrorBanner: document.getElementById('booksErrorBanner'),
  uploadNoticeBanner: document.getElementById('uploadNoticeBanner'),
  chapterErrorBanner: document.getElementById('chapterErrorBanner'),
  chapterErrorText: document.getElementById('chapterErrorText'),
  retryGenerateBtn: document.getElementById('retryGenerateBtn'),
  generatingPanel: document.getElementById('generatingPanel'),
  emptyBankPanel: document.getElementById('emptyBankPanel'),
  emptyUploadBtn: document.getElementById('emptyUploadBtn'),

  chapterUsagePanel: document.getElementById('chapterUsagePanel'),
  questionBankPanel: document.getElementById('questionBankPanel'),
  qbCountLabel: document.getElementById('qbCountLabel'),
  qbToggleAnswersBtn: document.getElementById('qbToggleAnswersBtn'),
  qbCopyBtn: document.getElementById('qbCopyBtn'),
  qbRefreshBtn: document.getElementById('qbRefreshBtn'),
  questionSummaryBar: document.getElementById('questionSummaryBar'),
  questionBankList: document.getElementById('questionBankList'),
  qbPagination: document.getElementById('qbPagination'),
  qbPrevBtn: document.getElementById('qbPrevBtn'),
  qbPageLabel: document.getElementById('qbPageLabel'),
  qbNextBtn: document.getElementById('qbNextBtn'),

  readerOverlay: document.getElementById('readerOverlay'),
  artifactPane: document.getElementById('artifactPane'),
  artifactTitle: document.getElementById('artifactTitle'),
  artifactMeta: document.getElementById('artifactMeta'),
  artifactCopyBtn: document.getElementById('artifactCopyBtn'),
  artifactCloseBtn: document.getElementById('artifactCloseBtn'),
  artifactBody: document.getElementById('artifactBody'),
};

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function isSafeUrl(url) {
  const trimmed = String(url || '').trim();
  if (!trimmed) return false;
  if (trimmed.startsWith('/') || trimmed.startsWith('#')) return true;
  try {
    const parsed = new URL(trimmed, window.location.origin);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

const LATEX_N_CMD_SRC =
  '(?:u|eq|eg|e|abla|otin|olimits|i|ot|sim|mid|parallel|cong|less|gtr|leq|geq|vdash|vDash|leftarrow|rightarrow|Leftarrow|Rightarrow|leftrightarrow|Leftrightarrow|atural|ewline)(?![A-Za-z])';
const LATEX_N_CMD_RE = new RegExp(`\\n(?=${LATEX_N_CMD_SRC})`, 'g');
const ESCAPED_NEWLINE_RE = new RegExp(`\\\\n(?!${LATEX_N_CMD_SRC})`, 'g');
const LATEX_T_GLOBAL_RE = /\t(?=(?:ext|imes|heta|au|frac|riangle|herefore|extstyle)(?![A-Za-z]))/g;
const LATEX_MATH_REPAIR_RE = new RegExp(
  `(\\$\\$[\\s\\S]+?\\$\\$|\\\\\\[[\\s\\S]+?\\\\\\]|\\\\\\([\\s\\S]+?\\\\\\)|\\$(?:[^\\n$]|\\n(?=${LATEX_N_CMD_SRC}))+?\\$)`,
  'g',
);

function repairBrokenLatexControlChars(text) {
  let cleaned = String(text || '').replace(/\x00/g, '').replace(/\r\n/g, '\n');
  cleaned = cleaned.replace(/\\u([0-9a-fA-F]{4})/g, (m, hex) => {
    const cp = parseInt(hex, 16);
    if (cp < 0x20 || (cp >= 0xd800 && cp <= 0xdfff)) return m;
    return String.fromCharCode(cp);
  });
  cleaned = cleaned.replace(ESCAPED_NEWLINE_RE, '\n');
  cleaned = cleaned.replace(/\x0c(?=[A-Za-z])/g, '\\f').replace(/\x0c/g, '');
  cleaned = cleaned.replace(/\x08(?=[A-Za-z])/g, '\\b').replace(/\x08/g, '');
  cleaned = cleaned.replace(/\r\{l\}ambda/g, '\\lambda');
  cleaned = cleaned.replace(/\r(?=[A-Za-z])/g, '\\r').replace(/\r/g, ' ');
  cleaned = cleaned.replace(LATEX_T_GLOBAL_RE, '\\t');
  cleaned = cleaned.replace(LATEX_MATH_REPAIR_RE, (span) =>
    span.replace(/\t(?=[A-Za-z])/g, '\\t').replace(LATEX_N_CMD_RE, '\\n'),
  );
  return cleaned;
}

function protectMathExpressions(text) {
  const repaired = repairBrokenLatexControlChars(text);
  const tokens = [];
  const pattern = /(```[\s\S]*?```|`[^`\n]+`|\\\$|\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|\$(?!\s)([^\n$]+?)\$)/g;
  const output = repaired.replace(pattern, (match) => {
    if (match.startsWith('`') || match === '\\$') {
      return match;
    }
    let displayMode = false;
    let expr = match;
    if (match.startsWith('$$') && match.endsWith('$$')) {
      displayMode = true;
      expr = match.slice(2, -2);
    } else if (match.startsWith('\\[') && match.endsWith('\\]')) {
      displayMode = true;
      expr = match.slice(2, -2);
    } else if (match.startsWith('\\(') && match.endsWith('\\)')) {
      expr = match.slice(2, -2);
    } else if (match.startsWith('$') && match.endsWith('$')) {
      expr = match.slice(1, -1);
    }
    const idx = tokens.length;
    tokens.push({ expr: expr.trim(), displayMode });
    return `@@KBMATH_${idx}@@`;
  });
  return { output, tokens };
}

function normalizeKatexExpr(expr) {
  let normalized = String(expr || '')
    // KaTeX throws "Got group of unknown type: 'internal'" when ^ or _ directly follows a math spacing command (\;, \,, \:, \!, \ , \quad, \qquad).
    .replace(/(\\(?:[,;:! ]|quad|qquad))\s*([_^])/g, '$1{}$2')
    // KaTeX has no built-in \rupee command; convert \text{\rupee} or \rupee to \text{₹}.
    .replace(/\\text\{\s*\\rupee\s*\}/g, '\\text{₹}')
    .replace(/\\rupee(?![A-Za-z])\s*/g, '\\text{₹}');
  // Move math-mode Greek letters (e.g. \mu) out of \text{...} so KaTeX text mode does not reject them.
  const textMathCmdRe =
    /\\text\{([^{}]*?)\\(alpha|beta|gamma|delta|epsilon|theta|lambda|mu|nu|pi|rho|sigma|tau|phi|psi|omega|Delta|Omega)(?![A-Za-z])([^{}]*?)\}/g;
  let prev;
  do {
    prev = normalized;
    normalized = normalized.replace(textMathCmdRe, (_, before, cmd, after) => {
      const afterTrimmed = after.replace(/^\s+/, '');
      return `${before ? `\\text{${before}}` : ''}\\${cmd}${afterTrimmed ? `\\text{${afterTrimmed}}` : ''}`;
    });
  } while (normalized !== prev);
  return normalized;
}

function restoreMathExpressions(html, tokens) {
  if (!tokens.length) return html;
  return String(html).replace(/@@KBMATH_(\d+)@@/g, (_, idxStr) => {
    const item = tokens[Number(idxStr)];
    if (!item) return '';
    const expr = normalizeKatexExpr(item.expr);
    if (typeof window !== 'undefined' && window.katex && typeof window.katex.renderToString === 'function') {
      try {
        return window.katex.renderToString(expr, {
          displayMode: item.displayMode,
          throwOnError: false,
          trust: false,
        });
      } catch {
        // Fallback below if KaTeX throws
      }
    }
    return item.displayMode
      ? `<div class="math-fallback-block">${escapeHtml(expr)}</div>`
      : `<span class="math-fallback">${escapeHtml(expr)}</span>`;
  });
}

function fallbackInlineMarkdown(str) {
  return escapeHtml(str)
    .replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (_, alt, url) =>
      isSafeUrl(url) ? `<img src="${escapeHtml(url)}" alt="${alt}" loading="lazy" />` : alt
    )
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, label, url) =>
      isSafeUrl(url)
        ? `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${label}</a>`
        : label
    )
    .replace(/`([^`]+)`/g, '<code class="inline-code">$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/\*([^*\n]+)\*/g, '<em>$1</em>');
}

function fallbackMarkdownToHtml(text) {
  const blocks = String(text || '').replace(/\r\n/g, '\n').split(/\n{2,}/);
  return blocks
    .map((block) => {
      const trimmed = block.trim();
      if (!trimmed) return '';
      if (trimmed.startsWith('```') && trimmed.endsWith('```')) {
        const inner = trimmed.replace(/^```[^\n]*\n?/, '').replace(/```$/, '');
        return `<pre><code>${escapeHtml(inner)}</code></pre>`;
      }
      if (/^---+$|^\*\*\*+$/.test(trimmed)) {
        return '<hr />';
      }
      const lines = trimmed.split('\n');
      if (lines.length === 1) {
        const hMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
        if (hMatch) {
          const level = hMatch[1].length;
          return `<h${level}>${fallbackInlineMarkdown(hMatch[2])}</h${level}>`;
        }
      }
      if (lines.length >= 2 && lines[0].includes('|') && /^\s*\|?[\s:-]+\|/.test(lines[1])) {
        const splitRow = (line) =>
          line
            .trim()
            .replace(/^\|/, '')
            .replace(/\|$/, '')
            .split('|')
            .map((c) => c.trim());
        const headers = splitRow(lines[0]);
        const bodyRows = lines.slice(2).map(splitRow);
        const thead = `<thead><tr>${headers.map((h) => `<th>${fallbackInlineMarkdown(h)}</th>`).join('')}</tr></thead>`;
        const tbody = `<tbody>${bodyRows
          .map((row) => `<tr>${row.map((cell) => `<td>${fallbackInlineMarkdown(cell)}</td>`).join('')}</tr>`)
          .join('')}</tbody>`;
        return `<table>${thead}${tbody}</table>`;
      }
      if (lines.every((l) => /^\s*>\s?/.test(l))) {
        const inner = lines.map((l) => fallbackInlineMarkdown(l.replace(/^\s*>\s?/, ''))).join('<br>');
        return `<blockquote><p>${inner}</p></blockquote>`;
      }
      if (lines.every((l) => /^\d+\.\s+/.test(l.trim()))) {
        const items = lines.map((l) => `<li>${fallbackInlineMarkdown(l.trim().replace(/^\d+\.\s+/, ''))}</li>`).join('');
        return `<ol>${items}</ol>`;
      }
      if (lines.every((l) => /^[-*]\s+/.test(l.trim()))) {
        const items = lines.map((l) => `<li>${fallbackInlineMarkdown(l.trim().replace(/^[-*]\s+/, ''))}</li>`).join('');
        return `<ul>${items}</ul>`;
      }
      return `<p>${lines.map(fallbackInlineMarkdown).join('<br>')}</p>`;
    })
    .join('');
}

function sanitizeRenderedHtml(rawHtml) {
  if (typeof window !== 'undefined' && window.DOMPurify && typeof window.DOMPurify.sanitize === 'function') {
    return window.DOMPurify.sanitize(rawHtml, {
      USE_PROFILES: { html: true },
      ADD_ATTR: ['target', 'rel', 'loading'],
    });
  }
  return rawHtml;
}

function renderMarkdownHtml(text) {
  const { output, tokens } = protectMathExpressions(text);
  const cleanedOutput = output.replace(/\\text\{([^{}]*)\}/g, (_, inner) => inner);
  let html;
  if (typeof window !== 'undefined' && window.marked && typeof window.marked.parse === 'function') {
    html = window.marked.parse(cleanedOutput, { gfm: true, breaks: true });
  } else {
    html = fallbackMarkdownToHtml(cleanedOutput);
  }
  html = sanitizeRenderedHtml(html);
  html = html.replace(/<table([\s\S]*?)<\/table>/g, '<div class="md-table-wrap"><table$1</table></div>');
  return restoreMathExpressions(html, tokens);
}

function renderInlineMarkdownHtml(str) {
  const { output, tokens } = protectMathExpressions(str);
  const cleanedOutput = output.replace(/\\text\{([^{}]*)\}/g, (_, inner) => inner);
  let html;
  if (typeof window !== 'undefined' && window.marked && typeof window.marked.parseInline === 'function') {
    html = window.marked.parseInline(cleanedOutput, { gfm: true });
  } else {
    html = fallbackInlineMarkdown(cleanedOutput);
  }
  html = sanitizeRenderedHtml(html);
  return restoreMathExpressions(html, tokens);
}

function formatInlineText(str) {
  return renderInlineMarkdownHtml(str);
}

function formatProseHtml(text) {
  return renderMarkdownHtml(text);
}

function parseQuestionAndOptions(text, type) {
  const raw = repairBrokenLatexControlChars(text).trim();
  if (type !== 'mcq') {
    return { stem: raw, options: null };
  }

  const lines = raw.split('\n').map((l) => l.trim()).filter(Boolean);
  const optionRe = /^[\(\[]?([A-Da-d])[\)\.\:]\s+(.+)$/;
  const stemLines = [];
  const options = [];

  for (const line of lines) {
    const match = line.match(optionRe);
    if (match) {
      options.push(match[2].trim());
    } else if (options.length === 0) {
      stemLines.push(line);
    } else {
      options[options.length - 1] = `${options[options.length - 1]} ${line}`;
    }
  }

  if (options.length >= 2 && stemLines.length > 0) {
    return { stem: stemLines.join('\n'), options };
  }
  return { stem: raw, options: null };
}

function formatQuestionType(type) {
  if (type === 'mcq') return 'Multiple Choice';
  if (type === 'short_answer') return 'Short Answer';
  if (type === 'long_answer') return 'Long Answer';
  return String(type || 'Question');
}

function formatDifficultyLabel(difficulty) {
  const value = String(difficulty || '').toLowerCase();
  return value ? value.charAt(0).toUpperCase() + value.slice(1) : 'Standard';
}

function formatNumber(n) {
  return n != null && Number.isFinite(Number(n)) ? Number(n).toLocaleString() : '—';
}

function formatDuration(ms) {
  if (ms == null || !Number.isFinite(Number(ms))) return '—';
  const num = Number(ms);
  return num < 1000 ? `${num} ms` : `${(num / 1000).toFixed(2)} s`;
}

function summarizeQuestions(questions) {
  const summary = {
    total: 0,
    easy: 0,
    medium: 0,
    hard: 0,
    mcq: 0,
    short_answer: 0,
    long_answer: 0,
  };
  if (!Array.isArray(questions)) return summary;
  summary.total = questions.length;
  for (const q of questions) {
    const d = String(q.difficulty || '').toLowerCase();
    if (d === 'easy' || d === 'medium' || d === 'hard') summary[d] += 1;
    const t = String(q.type || '').toLowerCase();
    if (t === 'mcq' || t === 'short_answer' || t === 'long_answer') summary[t] += 1;
  }
  return summary;
}

function formatSummaryLine(summary) {
  const parts = [];
  if (summary.mcq) parts.push(`MCQ ${summary.mcq}`);
  if (summary.short_answer) parts.push(`Short ${summary.short_answer}`);
  if (summary.long_answer) parts.push(`Long ${summary.long_answer}`);
  const diffs = [];
  if (summary.easy) diffs.push(`Easy ${summary.easy}`);
  if (summary.medium) diffs.push(`Medium ${summary.medium}`);
  if (summary.hard) diffs.push(`Hard ${summary.hard}`);
  return [parts.join(' · '), diffs.join(' · ')].filter(Boolean).join(' | ');
}

function recordChapterGeneration(chapter, data) {
  if (!chapter || !data || typeof data !== 'object') return null;
  const questions = Array.isArray(data.questions) ? data.questions : [];
  return {
    id: Number(chapter.id),
    name: chapter.name,
    summary: summarizeQuestions(questions),
    input_tokens: data.input_tokens ?? null,
    output_tokens: data.output_tokens ?? null,
    cached_tokens: data.cached_tokens ?? null,
    total_tokens: data.total_tokens ?? null,
    response_time_ms: data.response_time_ms ?? null,
  };
}

function getChapterById(chapterId) {
  const allChapters = Object.values(state.chaptersByBook).flat();
  return allChapters.find((c) => Number(c.id) === Number(chapterId)) || null;
}

function getChapterNameById(chapterId) {
  const found = getChapterById(chapterId);
  return found ? found.name : `Chapter #${chapterId}`;
}

function getSelectedBook() {
  if (!state.qbFilters.bookId) return null;
  return state.books.find((b) => String(b.id) === String(state.qbFilters.bookId)) || null;
}

function getSelectedQuestionsList() {
  return state.selectedOrder
    .map((id) => state.selectedQuestions[id])
    .filter(Boolean);
}

function setQuestionSelected(question, checked) {
  if (!question || question.id == null) return;
  const key = String(question.id);
  if (checked) {
    if (!state.selectedQuestions[key]) {
      state.selectedOrder.push(key);
    }
    state.selectedQuestions[key] = question;
  } else {
    delete state.selectedQuestions[key];
    state.selectedOrder = state.selectedOrder.filter((id) => id !== key);
  }
}

function clearSelectedQuestions() {
  state.selectedQuestions = {};
  state.selectedOrder = [];
}

function shuffleArray(items) {
  const arr = items.slice();
  for (let i = arr.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [arr[i], arr[j]] = [arr[j], arr[i]];
  }
  return arr;
}

function syncExportMetadataFromFilters() {
  const book = getSelectedBook();
  const chapter = getSelectedFilterChapter();

  if (!state.exportTitleEdited) {
    const defaultTitle = chapter
      ? chapter.name
      : book
        ? book.name
        : 'Practice Test';
    el.exportTitleInput.value = defaultTitle;
  }
  if (!state.exportSubjectEdited) {
    el.exportSubjectInput.value = book && book.subject ? book.subject : '';
  }
  if (!state.exportGradeEdited) {
    el.exportGradeInput.value = book && book.grade != null ? String(book.grade) : '';
  }
}

function getSelectedFilterChapter() {
  if (!state.qbFilters.bookId || !state.qbFilters.chapterId) return null;
  const chapters = state.chaptersByBook[Number(state.qbFilters.bookId)] || [];
  return chapters.find((c) => String(c.id) === String(state.qbFilters.chapterId)) || null;
}

function hasActiveFilters() {
  return Boolean(
    state.qbFilters.bookId ||
      state.qbFilters.chapterId ||
      state.qbFilters.difficulty ||
      state.qbFilters.type,
  );
}

function formatQuestionsPlainText(questions) {
  if (!Array.isArray(questions) || questions.length === 0) return '';
  return questions
    .map((q) => `${q.question}\nAnswer: ${q.answer}`)
    .join('\n\n');
}

async function copyText(text) {
  if (!text) return false;
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

async function apiJson(path, init) {
  const res = await fetch(path, init);
  const ct = res.headers.get('content-type') || '';
  const body = ct.includes('application/json') ? await res.json() : await res.text();
  if (!res.ok) {
    const detail =
      body && typeof body === 'object' && 'detail' in body
        ? String(body.detail)
        : body && typeof body === 'object' && 'error' in body && body.error
          ? String(body.error)
          : typeof body === 'string' && body
            ? body
            : `Request failed (${res.status})`;
    throw new Error(detail);
  }
  return body;
}

async function fetchChaptersForBook(bookId, { silent = false } = {}) {
  if (bookId == null || bookId === '') return [];
  const id = Number(bookId);
  if (!silent) {
    state.chaptersLoading = true;
    renderFilters();
  }
  try {
    const payload = await apiJson(`/chapters/?book_id=${encodeURIComponent(id)}`);
    const chapters = Array.isArray(payload.data) ? payload.data : [];
    state.chaptersByBook[id] = chapters;
    return chapters;
  } catch {
    return state.chaptersByBook[id] || [];
  } finally {
    if (!silent) {
      state.chaptersLoading = false;
      renderAll();
    }
  }
}

async function fetchBooks() {
  state.booksLoading = true;
  state.booksError = null;
  renderAll();
  try {
    const payload = await apiJson('/books/?page=1&size=50');
    state.books = Array.isArray(payload.data) ? payload.data : [];
    await Promise.all(
      state.books
        .filter((b) => !state.chaptersByBook[b.id])
        .map((b) => fetchChaptersForBook(b.id, { silent: true })),
    );
  } catch (err) {
    state.booksError = err.message || 'Unable to load textbooks.';
  } finally {
    state.booksLoading = false;
    renderAll();
  }
}

async function fetchSavedQuestions() {
  state.bankLoading = true;
  state.bankError = null;
  state.copiedAll = false;
  renderBankView();

  try {
    const query = new URLSearchParams({
      page: String(state.bankPage),
      size: String(QB_PAGE_SIZE),
    });
    if (state.qbFilters.bookId) query.set('book_id', state.qbFilters.bookId);
    if (state.qbFilters.chapterId) query.set('chapter_id', state.qbFilters.chapterId);
    if (state.qbFilters.difficulty) query.set('difficulty', state.qbFilters.difficulty);
    if (state.qbFilters.type) query.set('type', state.qbFilters.type);

    const payload = await apiJson(`/questions/?${query.toString()}`);
    state.bankItems = Array.isArray(payload.data) ? payload.data : [];
  } catch (err) {
    state.bankError = err.message || 'Unable to load questions.';
  } finally {
    state.bankLoading = false;
    renderBankView();
  }
}

async function pickRandomQuestionsForExport() {
  if (state.exportPickingRandom || state.exportBusy) return;
  const requested = Math.max(1, Math.min(100, Number(el.randomCountInput.value) || 10));
  el.randomCountInput.value = String(requested);

  state.exportPickingRandom = true;
  state.exportError = null;
  state.exportResultUrl = null;
  renderExportPanel();

  try {
    const pool = [];
    const batchSize = 100;
    for (let page = 1; page <= 5; page += 1) {
      const query = new URLSearchParams({
        page: String(page),
        size: String(batchSize),
      });
      if (state.qbFilters.bookId) query.set('book_id', state.qbFilters.bookId);
      if (state.qbFilters.chapterId) query.set('chapter_id', state.qbFilters.chapterId);
      if (state.qbFilters.difficulty) query.set('difficulty', state.qbFilters.difficulty);
      if (state.qbFilters.type) query.set('type', state.qbFilters.type);

      const payload = await apiJson(`/questions/?${query.toString()}`);
      const batch = Array.isArray(payload.data) ? payload.data : [];
      pool.push(...batch);
      if (batch.length < batchSize) break;
    }

    if (pool.length === 0) {
      throw new Error('No questions match the current filters.');
    }

    const picked = shuffleArray(pool).slice(0, requested);
    clearSelectedQuestions();
    picked.forEach((q) => setQuestionSelected(q, true));
    syncExportMetadataFromFilters();
  } catch (err) {
    state.exportError = err.message || 'Unable to pick random questions.';
  } finally {
    state.exportPickingRandom = false;
    renderBankView();
  }
}

async function triggerPdfDownload(url, title) {
  if (!url) return;
  const slug = String(title || 'test')
    .trim()
    .replace(/[^A-Za-z0-9._-]+/g, '-')
    .replace(/^[.-]+|[.-]+$/g, '')
    .toLowerCase();
  const filename = `${slug || 'test'}.pdf`;

  try {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const blob = await res.blob();
    const blobUrl = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = blobUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(blobUrl), 10000);
  } catch {
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    document.body.appendChild(link);
    link.click();
    link.remove();
  }
}

async function exportSelectedPdf() {
  const selected = getSelectedQuestionsList();
  if (selected.length === 0 || state.exportBusy) return;

  const title = el.exportTitleInput.value.trim();
  if (!title) {
    state.exportError = 'Please enter a test title before exporting.';
    renderExportPanel();
    return;
  }

  const subject = el.exportSubjectInput.value.trim();
  const gradeRaw = el.exportGradeInput.value.trim();
  const grade = gradeRaw ? Number(gradeRaw) || gradeRaw : null;

  state.exportBusy = true;
  state.exportError = null;
  state.exportResultUrl = null;
  state.exportCopiedLink = false;
  renderExportPanel();

  try {
    const payload = await apiJson('/questions/export-pdf', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title,
        grade,
        subject: subject || null,
        show_answers: Boolean(el.exportShowAnswersInput.checked),
        questions: selected.map((q) => ({
          type: q.type,
          question: q.question,
          answer: q.answer,
        })),
      }),
    });
    state.exportResultUrl = typeof payload.data === 'string' ? payload.data.trim() : '';
    if (state.exportResultUrl) {
      await triggerPdfDownload(state.exportResultUrl, title);
    }
  } catch (err) {
    state.exportError = err.message || 'Failed to export PDF.';
  } finally {
    state.exportBusy = false;
    renderExportPanel();
  }
}

async function generateForChapter(chapter) {
  if (!chapter || state.generating) return;

  state.generating = true;
  state.generateError = null;
  state.failedChapter = null;
  state.uploadNotice = '';
  state.generationBatch = [];
  renderAll();

  try {
    const payload = await apiJson('/questions/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ chapter_id: Number(chapter.id) }),
    });
    const data = payload.data || {};
    const rec = recordChapterGeneration(chapter, data);
    state.generationBatch = rec ? [rec] : [];
    const summaryText = rec ? formatSummaryLine(rec.summary) : '';
    const count = rec ? rec.summary.total : 0;
    const tokenText =
      data.total_tokens != null
        ? ` · ${formatNumber(data.total_tokens)} tokens (${formatNumber(data.input_tokens)} in · ${formatNumber(data.output_tokens)} out · ${formatDuration(data.response_time_ms)})`
        : '';
    state.uploadNotice = `<strong>Generated ${count} ${count === 1 ? 'question' : 'questions'}</strong> for ${escapeHtml(chapter.name)}${summaryText ? ` (${escapeHtml(summaryText)})` : ''}${escapeHtml(tokenText)}.`;
    state.bankPage = 1;
    await fetchSavedQuestions();
  } catch (err) {
    state.failedChapter = chapter;
    state.generateError = err.message || 'Generation failed.';
  } finally {
    state.generating = false;
    renderAll();
  }
}

async function openReader(chapter) {
  if (!chapter) return;
  state.readerOpen = true;
  state.readerChapter = chapter;
  state.readerContent = '';
  state.readerLoading = true;
  state.readerError = null;
  state.readerCopied = false;
  renderReader();

  try {
    const payload = await apiJson(`/chapters/content/${encodeURIComponent(chapter.id)}`);
    state.readerContent = typeof payload.data === 'string' ? payload.data : '';
  } catch (err) {
    state.readerError = err.message || 'Unable to load chapter text.';
  } finally {
    state.readerLoading = false;
    renderReader();
  }
}

function closeReader() {
  state.readerOpen = false;
  renderReader();
}

function setView(view) {
  if (state.uploadBusy) return;
  state.view = view;
  if (view === 'upload') {
    state.readerOpen = false;
    state.uploadNotice = '';
    resetUploadForm();
  }
  renderAll();
}

function resetUploadForm() {
  state.pickedFile = null;
  state.uploadSteps = [];
  el.ingestForm.reset();
  el.dropzoneTitle.textContent = 'Drag a PDF here, or choose a file';
  el.dropzoneSub.textContent = 'PDF files only';
  el.ingestError.classList.add('hidden');
}

function renderTheme() {
  const isDark = state.theme === 'dark';
  el.kbRoot.dataset.theme = state.theme;
  const label = isDark ? 'Light Mode' : 'Dark Mode';
  el.themeToggleBtn.setAttribute('aria-label', label);
  el.themeToggleBtn.setAttribute('title', label);
  el.themeMoonIcon.classList.toggle('hidden', isDark);
  el.themeSunIcon.classList.toggle('hidden', !isDark);
}

function renderHeader() {
  el.tabBankBtn.setAttribute('aria-current', state.view === 'bank' ? 'page' : 'false');
  el.tabUploadBtn.setAttribute('aria-current', state.view === 'upload' ? 'page' : 'false');
}

function renderUploadView() {
  const isUpload = state.view === 'upload';
  el.uploadView.classList.toggle('hidden', !isUpload);
  if (!isUpload) return;

  el.ingestForm.classList.toggle('hidden', state.uploadBusy);
  el.uploadProgressPanel.classList.toggle('hidden', !state.uploadBusy);

  if (state.uploadBusy) {
    const total = Math.max(state.uploadSteps.length, 1);
    const settled = state.uploadSteps.filter(
      (s) => s.status === 'done' || s.status === 'failed',
    ).length;
    const activeSteps = state.uploadSteps.filter((s) => s.status === 'active');
    const rawPct = Math.round(((settled + (activeSteps.length > 0 ? 0.35 : 0)) / total) * 100);
    const pct = Math.max(8, Math.min(100, rawPct));

    el.uploadProgressLabel.textContent =
      activeSteps.length > 1
        ? `Generating questions (${activeSteps.length} chapters in parallel)…`
        : activeSteps.length === 1
          ? activeSteps[0].label
          : 'Finishing up…';
    el.uploadProgressPercent.textContent = `${pct}%`;
    el.uploadProgressBar.setAttribute('aria-valuenow', String(pct));
    el.uploadProgressFill.style.width = `${pct}%`;

    el.uploadStepsList.innerHTML = state.uploadSteps
      .map((step) => {
        const cls =
          step.status === 'done'
            ? 'step-state-done'
            : step.status === 'active'
              ? 'step-state-active'
              : step.status === 'failed'
                ? 'step-state-fail'
                : 'step-state-mute';
        const stateText =
          step.status === 'done'
            ? 'Done'
            : step.status === 'active'
              ? 'In progress'
              : step.status === 'failed'
                ? 'Failed'
                : 'Waiting';
        const indicator =
          step.status === 'active'
            ? '<span class="smooth-spinner smooth-spinner-sm" aria-hidden="true"></span>'
            : step.status === 'done'
              ? '<span class="step-dot step-dot-done" aria-hidden="true">✓</span>'
              : step.status === 'failed'
                ? '<span class="step-dot step-dot-fail" aria-hidden="true">✕</span>'
                : '<span class="step-dot" aria-hidden="true">•</span>';
        const metaLine = step.meta
          ? `<span class="step-meta">${escapeHtml(step.meta)}</span>`
          : '';
        return `<div class="step-row"><span class="step-label">${indicator}<span><span>${escapeHtml(step.label)}</span>${metaLine}</span></span><strong class="${cls}">${stateText}</strong></div>`;
      })
      .join('');
  }
}

function renderFilters() {
  el.qbBookSelect.disabled = state.booksLoading || state.books.length === 0;
  el.qbBookSelect.innerHTML =
    `<option value="">${state.booksLoading ? 'Loading textbooks…' : 'All textbooks'}</option>` +
    state.books
      .map((b) => {
        const meta = b.grade ? ` · Class ${b.grade}` : b.subject ? ` · ${b.subject}` : '';
        const selected = String(b.id) === String(state.qbFilters.bookId) ? 'selected' : '';
        return `<option value="${b.id}" ${selected}>${escapeHtml(b.name + meta)}</option>`;
      })
      .join('');

  const bookIdNum = state.qbFilters.bookId ? Number(state.qbFilters.bookId) : null;
  const chapters = bookIdNum != null ? state.chaptersByBook[bookIdNum] || [] : [];
  el.qbChapterSelect.disabled = bookIdNum == null || state.chaptersLoading || chapters.length === 0;
  el.qbChapterSelect.innerHTML =
    `<option value="">${
      bookIdNum == null
        ? 'All chapters'
        : state.chaptersLoading
          ? 'Loading chapters…'
          : chapters.length === 0
            ? 'No chapters'
            : 'All chapters'
    }</option>` +
    chapters
      .map((c) => {
        const selected = String(c.id) === String(state.qbFilters.chapterId) ? 'selected' : '';
        return `<option value="${c.id}" ${selected}>${escapeHtml(c.name)}</option>`;
      })
      .join('');

  const selectedChapter = getSelectedFilterChapter();
  el.readChapterBtn.classList.toggle('hidden', !selectedChapter);

  el.qbDifficultySelect.value = state.qbFilters.difficulty;
  el.qbTypeSelect.value = state.qbFilters.type;

  el.qbClearFiltersBtn.classList.toggle('hidden', !hasActiveFilters());
  el.filtersStatusBadge.classList.toggle('hidden', !hasActiveFilters());
}

function renderQuestionRowHtml(q, index) {
  const diff = String(q.difficulty || 'medium').toLowerCase();
  const diffClass = ['easy', 'medium', 'hard'].includes(diff) ? `diff-${diff}` : 'diff-medium';
  const label = q.id != null ? `Question #${q.id}` : `Question ${index + 1}`;
  const isOpen = Boolean(state.openAnswers[q.id]);
  const isSelected = q.id != null && Boolean(state.selectedQuestions[String(q.id)]);
  const parsed = parseQuestionAndOptions(q.question, q.type);
  const chapterName = getChapterNameById(q.chapter_id);

  const optionsHtml = parsed.options
    ? `<ol type="A" class="q-options">${parsed.options
        .map((opt) => `<li>${formatInlineText(opt)}</li>`)
        .join('')}</ol>`
    : '';

  return `
    <article class="row ${isSelected ? 'row-selected' : ''}">
      <div class="q-meta">
        <strong class="q-num">${escapeHtml(label)}</strong>
        <span class="${diffClass}">${escapeHtml(formatDifficultyLabel(q.difficulty))}</span>
        <span>${escapeHtml(formatQuestionType(q.type))}</span>
        <span>Chapter: ${escapeHtml(chapterName)}</span>
        ${
          q.id != null
            ? `<label class="q-select-label noprint"><input type="checkbox" class="q-select-checkbox" data-q-select="${q.id}" ${isSelected ? 'checked' : ''} /><span>Select</span></label>`
            : ''
        }
      </div>
      <div class="q-text">${formatProseHtml(parsed.stem)}</div>
      ${optionsHtml}
      <div>
        <button
          type="button"
          class="answer-toggle noprint"
          aria-expanded="${isOpen ? 'true' : 'false'}"
          data-q-toggle="${q.id}"
        >${isOpen ? 'Hide Answer' : 'View Answer'}</button>
      </div>
      ${
        isOpen
          ? `<div class="answer-box"><strong>Answer:</strong> ${formatProseHtml(q.answer || '')}</div>`
          : ''
      }
    </article>
  `;
}

function renderExportPanel() {
  const selectedCount = getSelectedQuestionsList().length;
  el.exportSelectedCount.textContent = `${selectedCount} selected`;
  el.clearSelectedBtn.classList.toggle('hidden', selectedCount === 0);
  el.selectVisibleBtn.disabled = state.bankLoading || state.bankItems.length === 0;

  el.pickRandomBtn.disabled = state.exportPickingRandom || state.exportBusy;
  el.pickRandomBtn.textContent = state.exportPickingRandom ? 'Picking…' : 'Pick Random';

  el.exportPdfBtn.disabled = selectedCount === 0 || state.exportBusy || state.exportPickingRandom;
  el.exportPdfBtn.textContent = state.exportBusy
    ? 'Exporting…'
    : selectedCount > 0
      ? `Export PDF (${selectedCount})`
      : 'Export PDF';

  if (state.exportError) {
    el.exportErrorBanner.textContent = state.exportError;
    el.exportErrorBanner.classList.remove('hidden');
  } else {
    el.exportErrorBanner.classList.add('hidden');
  }

  if (state.exportResultUrl !== null) {
    const hasUrl = Boolean(state.exportResultUrl);
    el.exportSuccessText.textContent = hasUrl
      ? 'Test PDF is ready on S3.'
      : 'PDF generated (no S3 link returned yet).';
    el.exportLinkActions.classList.toggle('hidden', !hasUrl);
    if (hasUrl) {
      el.exportPdfLink.href = state.exportResultUrl;
      el.copyExportLinkBtn.textContent = state.exportCopiedLink ? 'Copied' : 'Copy Link';
    }
    el.exportSuccessBanner.classList.remove('hidden');
  } else {
    el.exportSuccessBanner.classList.add('hidden');
  }
}

function renderBankView() {
  const isBank = state.view === 'bank';
  el.bankView.classList.toggle('hidden', !isBank);
  if (!isBank) return;

  renderFilters();
  syncExportMetadataFromFilters();
  renderExportPanel();

  if (state.booksError) {
    el.booksErrorBanner.textContent = state.booksError;
    el.booksErrorBanner.classList.remove('hidden');
  } else {
    el.booksErrorBanner.classList.add('hidden');
  }

  if (state.uploadNotice) {
    el.uploadNoticeBanner.innerHTML = state.uploadNotice;
    el.uploadNoticeBanner.classList.remove('hidden');
  } else {
    el.uploadNoticeBanner.classList.add('hidden');
  }

  if (state.generateError && state.failedChapter) {
    el.chapterErrorText.innerHTML = `<strong>${escapeHtml(state.failedChapter.name)} has no new questions yet.</strong> ${escapeHtml(state.generateError)}`;
    el.chapterErrorBanner.classList.remove('hidden');
  } else {
    el.chapterErrorBanner.classList.add('hidden');
  }

  el.generatingPanel.classList.toggle('hidden', !state.generating);

  // Per-chapter token usage tables (persisted PDF ingestion tokens + latest question generation batch)
  const selectedBook = getSelectedBook();
  const selectedChapter = getSelectedFilterChapter();
  const bookChapters =
    selectedBook && Array.isArray(state.chaptersByBook[Number(selectedBook.id)])
      ? state.chaptersByBook[Number(selectedBook.id)]
      : [];
  const ingestionChapters = (selectedChapter ? [selectedChapter] : bookChapters).filter(
    (c) => c.total_tokens != null || c.input_tokens != null || c.output_tokens != null,
  );
  const showIngestionUsage = !state.generating && (ingestionChapters.length > 0 || (selectedBook && selectedBook.total_tokens != null));

  const batchChapters = state.generationBatch.filter(
    (c) => c.total_tokens != null || c.input_tokens != null || c.output_tokens != null,
  );
  const showBatchUsage = !state.generating && batchChapters.length > 0;
  const showUsagePanel = showIngestionUsage || showBatchUsage;
  el.chapterUsagePanel.classList.toggle('hidden', !showUsagePanel);

  if (showUsagePanel) {
    const sections = [];

    if (showIngestionUsage) {
      let ingIn = 0;
      let ingOut = 0;
      let ingCached = 0;
      let ingAll = 0;
      const ingRows = ingestionChapters
        .map((c) => {
          ingIn += Number(c.input_tokens || 0);
          ingOut += Number(c.output_tokens || 0);
          ingCached += Number(c.cached_tokens || 0);
          ingAll += Number(c.total_tokens || 0);
          return `
            <tr>
              <td>${escapeHtml(c.name)}</td>
              <td>${formatNumber(c.input_tokens)}</td>
              <td>${formatNumber(c.output_tokens)}</td>
              <td>${formatNumber(c.cached_tokens)}</td>
              <td><strong>${formatNumber(c.total_tokens)}</strong></td>
            </tr>
          `;
        })
        .join('');

      const bookHasTotals = !selectedChapter && selectedBook && selectedBook.total_tokens != null;
      const headerTotal = bookHasTotals ? selectedBook.total_tokens : ingAll;
      const ingFooter = bookHasTotals
        ? `
          <tfoot>
            <tr>
              <td>Book Total (incl. TOC)</td>
              <td>${formatNumber(selectedBook.input_tokens)}</td>
              <td>${formatNumber(selectedBook.output_tokens)}</td>
              <td>${formatNumber(selectedBook.cached_tokens)}</td>
              <td>${formatNumber(selectedBook.total_tokens)}</td>
            </tr>
          </tfoot>
        `
        : ingestionChapters.length > 1
          ? `
            <tfoot>
              <tr>
                <td>Total (${ingestionChapters.length} chapters)</td>
                <td>${formatNumber(ingIn)}</td>
                <td>${formatNumber(ingOut)}</td>
                <td>${formatNumber(ingCached)}</td>
                <td>${formatNumber(ingAll)}</td>
              </tr>
            </tfoot>
          `
          : '';

      sections.push(`
        <div class="usage-header">
          <h2 class="panel-heading">PDF Ingestion Tokens by Chapter</h2>
          <span class="usage-total">Total: <strong>${formatNumber(headerTotal)}</strong> tokens</span>
        </div>
        <div class="usage-table-wrap">
          <table class="usage-table">
            <thead>
              <tr>
                <th>Chapter</th>
                <th>Input</th>
                <th>Output</th>
                <th>Cached</th>
                <th>Total Tokens</th>
              </tr>
            </thead>
            <tbody>${ingRows}</tbody>
            ${ingFooter}
          </table>
        </div>
      `);
    }

    if (showBatchUsage) {
      let totalIn = 0;
      let totalOut = 0;
      let totalCached = 0;
      let totalAll = 0;
      let totalMs = 0;
      let hasCached = false;
      let hasMs = false;

      const rowsHtml = batchChapters
        .map((c) => {
          totalIn += Number(c.input_tokens || 0);
          totalOut += Number(c.output_tokens || 0);
          if (c.cached_tokens != null) {
            hasCached = true;
            totalCached += Number(c.cached_tokens || 0);
          }
          totalAll += Number(c.total_tokens || 0);
          if (c.response_time_ms != null) {
            hasMs = true;
            totalMs += Number(c.response_time_ms || 0);
          }
          const info = `${c.summary.total} (${formatSummaryLine(c.summary)})`;
          return `
            <tr>
              <td>${escapeHtml(c.name)}</td>
              <td>${escapeHtml(info)}</td>
              <td>${formatNumber(c.input_tokens)}</td>
              <td>${formatNumber(c.output_tokens)}</td>
              <td>${formatNumber(c.cached_tokens)}</td>
              <td><strong>${formatNumber(c.total_tokens)}</strong></td>
              <td>${formatDuration(c.response_time_ms)}</td>
            </tr>
          `;
        })
        .join('');

      const footerRow =
        batchChapters.length > 1
          ? `
            <tfoot>
              <tr>
                <td>Total (${batchChapters.length} chapters)</td>
                <td>—</td>
                <td>${formatNumber(totalIn)}</td>
                <td>${formatNumber(totalOut)}</td>
                <td>${hasCached ? formatNumber(totalCached) : '—'}</td>
                <td>${formatNumber(totalAll)}</td>
                <td>${hasMs ? formatDuration(totalMs) : '—'}</td>
              </tr>
            </tfoot>
          `
          : '';

      sections.push(`
        <div class="usage-header">
          <h2 class="panel-heading">Question Generation Tokens by Chapter</h2>
          <span class="usage-total">Total: <strong>${formatNumber(totalAll)}</strong> tokens</span>
        </div>
        <div class="usage-table-wrap">
          <table class="usage-table">
            <thead>
              <tr>
                <th>Chapter</th>
                <th>Generated</th>
                <th>Input</th>
                <th>Output</th>
                <th>Cached</th>
                <th>Total Tokens</th>
                <th>Time</th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
            ${footerRow}
          </table>
        </div>
      `);
    }

    el.chapterUsagePanel.innerHTML = sections.join('');
  }

  const filtersActive = hasActiveFilters();
  const hasItems = state.bankItems.length > 0;
  const showEmptyLibrary =
    !state.generating &&
    !state.bankLoading &&
    !state.bankError &&
    !filtersActive &&
    state.bankPage === 1 &&
    !hasItems;

  el.emptyBankPanel.classList.toggle('hidden', !showEmptyLibrary);

  const showListPanel = !state.generating && !showEmptyLibrary;
  el.questionBankPanel.classList.toggle('hidden', !showListPanel);

  if (!showListPanel) {
    el.questionSummaryBar.classList.add('hidden');
    el.qbPagination.classList.add('hidden');
    return;
  }

  const count = state.bankItems.length;
  if (state.bankLoading) {
    el.qbCountLabel.textContent = 'Loading questions…';
    el.questionSummaryBar.classList.add('hidden');
    const skeletonRow = `
      <div class="row" aria-hidden="true">
        <div class="skeleton-line skeleton-meta"></div>
        <div class="skeleton-line skeleton-title"></div>
        <div class="skeleton-line skeleton-sub"></div>
      </div>
    `;
    el.questionBankList.innerHTML = `
      <div class="row" role="status" aria-label="Loading questions">
        <div class="progress-track">
          <div class="progress-indeterminate"></div>
        </div>
      </div>
      ${skeletonRow}${skeletonRow}${skeletonRow}
    `;
  } else if (state.bankError) {
    el.qbCountLabel.textContent = 'Unable to load questions';
    el.questionSummaryBar.classList.add('hidden');
    el.questionBankList.innerHTML = `<div class="row">${escapeHtml(state.bankError)}</div>`;
  } else {
    el.qbCountLabel.textContent =
      state.bankPage > 1
        ? `${count} ${count === 1 ? 'question' : 'questions'} · Page ${state.bankPage}`
        : `${count} ${count === 1 ? 'question' : 'questions'}`;

    if (hasItems) {
      const summary = summarizeQuestions(state.bankItems);
      el.questionSummaryBar.innerHTML = `
        <div class="summary-group">
          <span class="summary-label">Returned:</span>
          <span class="summary-chip"><strong>${summary.total}</strong> total</span>
          <span class="summary-chip"><span class="diff-easy">Easy</span> <strong>${summary.easy}</strong></span>
          <span class="summary-chip"><span class="diff-medium">Medium</span> <strong>${summary.medium}</strong></span>
          <span class="summary-chip"><span class="diff-hard">Hard</span> <strong>${summary.hard}</strong></span>
        </div>
        <div class="summary-group">
          <span class="summary-label">Types:</span>
          <span class="summary-chip">Multiple Choice <strong>${summary.mcq}</strong></span>
          <span class="summary-chip">Short Answer <strong>${summary.short_answer}</strong></span>
          <span class="summary-chip">Long Answer <strong>${summary.long_answer}</strong></span>
        </div>
      `;
      el.questionSummaryBar.classList.remove('hidden');
      el.questionBankList.innerHTML = state.bankItems.map(renderQuestionRowHtml).join('');
    } else {
      el.questionSummaryBar.classList.add('hidden');
      const selectedChapter = getSelectedFilterChapter();
      el.questionBankList.innerHTML = selectedChapter
        ? `<div class="row"><div>No questions match these filters for <strong>${escapeHtml(selectedChapter.name)}</strong>.</div><div><button type="button" class="btn primary" data-inline-generate="1">Generate Questions</button></div></div>`
        : '<div class="row">No questions match these filters.</div>';
    }
  }

  el.qbToggleAnswersBtn.classList.toggle('hidden', !hasItems);
  el.qbCopyBtn.classList.toggle('hidden', !hasItems);

  const allOpen = hasItems && state.bankItems.every((q) => Boolean(state.openAnswers[q.id]));
  el.qbToggleAnswersBtn.textContent = allOpen ? 'Hide All Answers' : 'Show All Answers';
  el.qbCopyBtn.textContent = state.copiedAll ? 'Copied' : 'Copy All';

  const showPagination = !state.bankLoading && !state.bankError && (state.bankPage > 1 || count === QB_PAGE_SIZE);
  el.qbPagination.classList.toggle('hidden', !showPagination);
  if (showPagination) {
    el.qbPrevBtn.disabled = state.bankPage <= 1;
    el.qbNextBtn.disabled = count < QB_PAGE_SIZE;
    el.qbPageLabel.textContent = `Page ${state.bankPage}`;
  }
}

function renderReader() {
  el.readerOverlay.classList.toggle('hidden', !state.readerOpen);
  if (!state.readerOpen || !state.readerChapter) return;

  el.artifactTitle.textContent = state.readerChapter.name;
  el.artifactCopyBtn.textContent = state.readerCopied ? 'Copied' : 'Copy';
  el.artifactCopyBtn.disabled = state.readerLoading || !state.readerContent;

  if (state.readerLoading) {
    el.artifactMeta.textContent = `Chapter #${state.readerChapter.id}`;
    el.artifactBody.innerHTML = `
      <div class="col" role="status" aria-label="Loading chapter text">
        <div class="progress-track">
          <div class="progress-indeterminate"></div>
        </div>
        <div class="skeleton-line skeleton-title"></div>
        <div class="skeleton-line"></div>
        <div class="skeleton-line skeleton-sub"></div>
      </div>
    `;
    return;
  }

  if (state.readerError) {
    el.artifactMeta.textContent = `Chapter #${state.readerChapter.id}`;
    el.artifactBody.innerHTML = `<div class="alert-error" role="alert">${escapeHtml(state.readerError)}</div>`;
    return;
  }

  const words = state.readerContent.trim() ? state.readerContent.trim().split(/\s+/).length : 0;
  const chTokens = state.readerChapter.total_tokens;
  const tokenMeta =
    chTokens != null
      ? ` · ${formatNumber(chTokens)} ingestion tokens (${formatNumber(state.readerChapter.input_tokens)} in · ${formatNumber(state.readerChapter.output_tokens)} out · ${formatNumber(state.readerChapter.cached_tokens)} cached)`
      : '';
  el.artifactMeta.textContent = `Chapter #${state.readerChapter.id} · ${words.toLocaleString()} words${tokenMeta}`;

  if (!state.readerContent.trim()) {
    el.artifactBody.innerHTML = '<p class="reader-body-note">No extracted text is stored for this chapter yet.</p>';
    return;
  }

  el.artifactBody.innerHTML = `<div class="md-content">${renderMarkdownHtml(state.readerContent)}</div>`;
}

function renderAll() {
  renderTheme();
  renderHeader();
  renderUploadView();
  renderBankView();
  renderReader();
}

function setPickedPdfFile(file) {
  state.pickedFile = file || null;
  el.ingestError.classList.add('hidden');
  if (file) {
    el.dropzoneTitle.textContent = 'Selected PDF';
    el.dropzoneSub.textContent = `${file.name} · ${(file.size / 1048576).toFixed(1)} MB`;
    if (!el.bookNameInput.value.trim()) {
      el.bookNameInput.value = file.name.replace(/\.pdf$/i, '').slice(0, 50);
    }
  } else {
    el.dropzoneTitle.textContent = 'Drag a PDF here, or choose a file';
    el.dropzoneSub.textContent = 'PDF files only';
  }
}

// Event bindings
el.brandBtn.addEventListener('click', () => setView('bank'));
el.tabBankBtn.addEventListener('click', () => setView('bank'));
el.tabUploadBtn.addEventListener('click', () => setView('upload'));
el.emptyUploadBtn.addEventListener('click', () => setView('upload'));
el.cancelUploadBtn.addEventListener('click', () => setView('bank'));

el.themeToggleBtn.addEventListener('click', () => {
  state.theme = state.theme === 'light' ? 'dark' : 'light';
  localStorage.setItem(THEME_KEY, state.theme);
  renderTheme();
});

el.qbBookSelect.addEventListener('change', (e) => {
  state.qbFilters.bookId = e.target.value;
  state.qbFilters.chapterId = '';
  state.bankPage = 1;
  state.uploadNotice = '';
  state.generationBatch = [];
  state.generateError = null;
  state.failedChapter = null;

  const bookIdNum = state.qbFilters.bookId ? Number(state.qbFilters.bookId) : null;
  const tasks = [fetchSavedQuestions()];
  if (bookIdNum != null && !state.chaptersByBook[bookIdNum]) {
    tasks.push(fetchChaptersForBook(bookIdNum));
  }
  Promise.all(tasks);
});

el.qbChapterSelect.addEventListener('change', (e) => {
  state.qbFilters.chapterId = e.target.value;
  state.bankPage = 1;
  state.uploadNotice = '';
  state.generationBatch = [];
  state.generateError = null;
  state.failedChapter = null;
  fetchSavedQuestions();
});

el.qbDifficultySelect.addEventListener('change', (e) => {
  state.qbFilters.difficulty = e.target.value;
  state.bankPage = 1;
  fetchSavedQuestions();
});

el.qbTypeSelect.addEventListener('change', (e) => {
  state.qbFilters.type = e.target.value;
  state.bankPage = 1;
  fetchSavedQuestions();
});

el.qbClearFiltersBtn.addEventListener('click', () => {
  state.qbFilters = { bookId: '', chapterId: '', difficulty: '', type: '' };
  state.bankPage = 1;
  state.uploadNotice = '';
  state.generationBatch = [];
  state.generateError = null;
  state.failedChapter = null;
  fetchSavedQuestions();
});

el.readChapterBtn.addEventListener('click', () => {
  const ch = getSelectedFilterChapter();
  if (ch) openReader(ch);
});

el.retryGenerateBtn.addEventListener('click', () => {
  if (state.failedChapter) generateForChapter(state.failedChapter);
});

el.qbToggleAnswersBtn.addEventListener('click', () => {
  const allOpen =
    state.bankItems.length > 0 && state.bankItems.every((q) => Boolean(state.openAnswers[q.id]));
  state.bankItems.forEach((q) => {
    state.openAnswers[q.id] = !allOpen;
  });
  renderBankView();
});

el.qbCopyBtn.addEventListener('click', async () => {
  if (state.bankItems.length === 0) return;
  const ok = await copyText(formatQuestionsPlainText(state.bankItems));
  if (ok) {
    state.copiedAll = true;
    renderBankView();
    setTimeout(() => {
      state.copiedAll = false;
      renderBankView();
    }, 1800);
  }
});

el.qbRefreshBtn.addEventListener('click', () => {
  state.uploadNotice = '';
  state.generationBatch = [];
  fetchBooks();
  fetchSavedQuestions();
});

el.questionBankList.addEventListener('click', (e) => {
  const toggleBtn = e.target.closest('[data-q-toggle]');
  if (toggleBtn) {
    const id = toggleBtn.getAttribute('data-q-toggle');
    state.openAnswers[id] = !state.openAnswers[id];
    renderBankView();
    return;
  }

  if (e.target.closest('[data-inline-generate]')) {
    const ch = getSelectedFilterChapter();
    if (ch) generateForChapter(ch);
  }
});

el.questionBankList.addEventListener('change', (e) => {
  const checkbox = e.target.closest('[data-q-select]');
  if (!checkbox) return;
  const id = checkbox.getAttribute('data-q-select');
  const question = state.bankItems.find((q) => String(q.id) === String(id));
  if (question) {
    setQuestionSelected(question, checkbox.checked);
    state.exportError = null;
    state.exportResultUrl = null;
    renderBankView();
  }
});

el.exportTitleInput.addEventListener('input', () => {
  state.exportTitleEdited = Boolean(el.exportTitleInput.value.trim());
});

el.exportSubjectInput.addEventListener('input', () => {
  state.exportSubjectEdited = Boolean(el.exportSubjectInput.value.trim());
});

el.exportGradeInput.addEventListener('input', () => {
  state.exportGradeEdited = Boolean(el.exportGradeInput.value.trim());
});

el.selectVisibleBtn.addEventListener('click', () => {
  state.bankItems.forEach((q) => setQuestionSelected(q, true));
  state.exportError = null;
  state.exportResultUrl = null;
  renderBankView();
});

el.clearSelectedBtn.addEventListener('click', () => {
  clearSelectedQuestions();
  state.exportError = null;
  state.exportResultUrl = null;
  renderBankView();
});

el.pickRandomBtn.addEventListener('click', pickRandomQuestionsForExport);
el.exportPdfBtn.addEventListener('click', exportSelectedPdf);

el.copyExportLinkBtn.addEventListener('click', async () => {
  if (!state.exportResultUrl) return;
  const ok = await copyText(state.exportResultUrl);
  if (ok) {
    state.exportCopiedLink = true;
    renderExportPanel();
    setTimeout(() => {
      state.exportCopiedLink = false;
      renderExportPanel();
    }, 1800);
  }
});

el.qbPrevBtn.addEventListener('click', () => {
  if (state.bankPage <= 1) return;
  state.bankPage -= 1;
  fetchSavedQuestions();
});

el.qbNextBtn.addEventListener('click', () => {
  if (state.bankItems.length < QB_PAGE_SIZE) return;
  state.bankPage += 1;
  fetchSavedQuestions();
});

el.readerOverlay.addEventListener('click', (e) => {
  if (e.target === el.readerOverlay) closeReader();
});

el.artifactCloseBtn.addEventListener('click', closeReader);

el.artifactCopyBtn.addEventListener('click', async () => {
  const ok = await copyText(state.readerContent);
  if (ok) {
    state.readerCopied = true;
    renderReader();
    setTimeout(() => {
      state.readerCopied = false;
      renderReader();
    }, 1800);
  }
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && state.readerOpen) {
    closeReader();
  }
});

el.pdfFileInput.addEventListener('change', (e) => {
  const file = e.target.files && e.target.files[0];
  setPickedPdfFile(file || null);
});

el.pdfDropzone.addEventListener('dragover', (e) => {
  e.preventDefault();
  el.pdfDropzone.classList.add('drag-over');
});

el.pdfDropzone.addEventListener('dragleave', () => {
  el.pdfDropzone.classList.remove('drag-over');
});

el.pdfDropzone.addEventListener('drop', (e) => {
  e.preventDefault();
  el.pdfDropzone.classList.remove('drag-over');
  const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
  if (file) {
    if (!file.name.toLowerCase().endsWith('.pdf') && file.type !== 'application/pdf') {
      el.ingestError.textContent = 'Please choose a PDF file.';
      el.ingestError.classList.remove('hidden');
      return;
    }
    setPickedPdfFile(file);
  }
});

el.ingestForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  el.ingestError.classList.add('hidden');

  const bookName = el.bookNameInput.value.trim();
  if (!state.pickedFile || !bookName) {
    el.ingestError.textContent = 'Please choose a PDF and enter the textbook name.';
    el.ingestError.classList.remove('hidden');
    return;
  }

  const fd = new FormData();
  fd.append('file', state.pickedFile);
  fd.append('name', bookName);
  if (el.bookSubjectInput.value.trim()) fd.append('subject', el.bookSubjectInput.value.trim());
  if (el.bookGradeInput.value) fd.append('grade', el.bookGradeInput.value);

  state.uploadBusy = true;
  state.uploadSteps = [
    { label: 'Uploading the PDF', status: 'active' },
    { label: 'Finding chapters', status: 'waiting' },
  ];
  renderUploadView();

  try {
    const prevIds = new Set(state.books.map((b) => b.id));
    const ingestPayload = await apiJson('/books/ingest', { method: 'POST', body: fd });
    const ingestData = ingestPayload && ingestPayload.data ? ingestPayload.data : {};
    state.uploadSteps[0].status = 'done';
    if (ingestData.total_tokens != null) {
      state.uploadSteps[0].meta = `${formatNumber(ingestData.total_tokens)} tokens (${formatNumber(ingestData.input_tokens)} in · ${formatNumber(ingestData.output_tokens)} out · ${formatNumber(ingestData.cached_tokens)} cached)`;
    }
    state.uploadSteps[1].status = 'active';
    renderUploadView();

    const booksPayload = await apiJson('/books/?page=1&size=50');
    const latestBooks = Array.isArray(booksPayload.data) ? booksPayload.data : [];
    state.books = latestBooks;

    const newBook =
      latestBooks.find((b) => !prevIds.has(b.id) && b.name === bookName) ||
      latestBooks.filter((b) => !prevIds.has(b.id)).sort((a, b) => b.id - a.id)[0] ||
      latestBooks.filter((b) => b.name === bookName).sort((a, b) => b.id - a.id)[0] ||
      null;

    let chapters = [];
    if (newBook) {
      chapters = await fetchChaptersForBook(newBook.id, { silent: true });
    }
    state.uploadSteps[1].status = 'done';

    const chapterSteps = chapters.map((ch) => ({
      chapter: ch,
      label: `Questions for ${ch.name}`,
      status: 'active',
    }));
    state.uploadSteps = state.uploadSteps.concat(chapterSteps);
    renderUploadView();

    let succeededCount = 0;
    let totalGeneratedQuestions = 0;
    let totalUploadTokens = 0;
    const aggregatedQuestions = [];
    const batchRecords = [];
    let firstFailedChapter = null;
    let firstFailureMsg = '';

    await Promise.all(
      chapterSteps.map(async (stepObj, index) => {
        try {
          const payload = await apiJson('/questions/generate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ chapter_id: Number(stepObj.chapter.id) }),
          });
          const data = payload.data || {};
          const rec = recordChapterGeneration(stepObj.chapter, data);
          if (rec) batchRecords[index] = rec;
          const qs = Array.isArray(data.questions) ? data.questions : [];
          aggregatedQuestions.push(...qs);
          totalGeneratedQuestions += qs.length;
          totalUploadTokens += Number(data.total_tokens || 0);
          const summary = summarizeQuestions(qs);
          const summaryLine = formatSummaryLine(summary);
          const tokenParts = [];
          if (data.total_tokens != null) {
            tokenParts.push(
              `${formatNumber(data.total_tokens)} tokens (${formatNumber(data.input_tokens)} in · ${formatNumber(data.output_tokens)} out)`,
            );
          }
          if (data.response_time_ms != null) {
            tokenParts.push(formatDuration(data.response_time_ms));
          }
          stepObj.meta = `${qs.length} questions${summaryLine ? ` (${summaryLine})` : ''}${tokenParts.length ? ` · ${tokenParts.join(' · ')}` : ''}`;
          stepObj.status = 'done';
          succeededCount += 1;
        } catch (err) {
          stepObj.status = 'failed';
          stepObj.meta = err.message || 'Generation failed.';
          if (!firstFailedChapter) {
            firstFailedChapter = stepObj.chapter;
            firstFailureMsg = err.message || 'Generation failed.';
          }
        }
        renderUploadView();
      }),
    );

    state.uploadBusy = false;
    state.generationBatch = batchRecords.filter(Boolean);
    state.view = 'bank';
    state.qbFilters = {
      bookId: newBook ? String(newBook.id) : '',
      chapterId: '',
      difficulty: '',
      type: '',
    };
    state.bankPage = 1;

    const overallSummary = formatSummaryLine(summarizeQuestions(aggregatedQuestions));
    const overallTokenText =
      totalUploadTokens > 0 ? ` · ${formatNumber(totalUploadTokens)} total tokens` : '';

    if (chapters.length === 0) {
      state.uploadNotice = '<strong>Upload complete.</strong> Textbook uploaded, no chapters detected.';
    } else if (succeededCount === chapters.length) {
      state.uploadNotice = `<strong>Upload complete.</strong> Generated ${totalGeneratedQuestions} questions across all ${chapters.length} ${chapters.length === 1 ? 'chapter' : 'chapters'}${overallSummary ? ` (${escapeHtml(overallSummary)})` : ''}${escapeHtml(overallTokenText)}.`;
    } else {
      state.uploadNotice = `<strong>Upload complete.</strong> Generated ${totalGeneratedQuestions} questions across ${succeededCount} of ${chapters.length} chapters${overallSummary ? ` (${escapeHtml(overallSummary)})` : ''}${escapeHtml(overallTokenText)}.`;
      state.failedChapter = firstFailedChapter;
      state.generateError = firstFailureMsg;
    }

    renderAll();
    await fetchSavedQuestions();
  } catch (err) {
    state.uploadBusy = false;
    el.ingestError.textContent = err.message || 'Failed to upload PDF.';
    el.ingestError.classList.remove('hidden');
    renderUploadView();
  }
});

// Collapse sidebar panels by default on mobile so questions are immediately visible
if (window.matchMedia && window.matchMedia('(max-width: 860px)').matches) {
  el.filtersPanel.open = false;
  el.exportPdfPanel.open = false;
}

// Initial load
renderAll();
fetchBooks();
fetchSavedQuestions();
