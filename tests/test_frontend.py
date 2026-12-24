import pathlib
import re
import shutil
import subprocess
import unittest

import main

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "static"


class FrontendIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        cls.css = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
        cls.js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")

    def test_app_js_passes_node_syntax_check(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node binary not found on PATH")
        proc = subprocess.run(
            [node, "--check", str(STATIC_DIR / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_every_get_element_by_id_in_app_js_exists_in_index_html(self):
        js_ids = set(
            re.findall(
                r"document\.getElementById\(['\"]([A-Za-z0-9_-]+)['\"]\)", self.js
            )
        )
        html_ids = set(re.findall(r"\bid=['\"]([A-Za-z0-9_-]+)['\"]", self.html))
        self.assertTrue(len(js_ids) > 20)
        missing = sorted(js_ids - html_ids)
        self.assertEqual(
            missing, [], f"Missing HTML element IDs referenced in app.js: {missing}"
        )

    def test_static_asset_links_exist_and_share_cache_bust_version(self):
        css_match = re.search(r'href="/static/(styles\.css\?v=\d+)"', self.html)
        js_match = re.search(r'src="/static/(app\.js\?v=\d+)"', self.html)
        self.assertIsNotNone(css_match)
        self.assertIsNotNone(js_match)
        self.assertTrue((STATIC_DIR / "styles.css").is_file())
        self.assertTrue((STATIC_DIR / "app.js").is_file())

    def test_api_paths_called_in_app_js_match_fastapi_routes(self):
        route_paths = set(main.app.openapi()["paths"].keys())
        expected_endpoints = [
            "/books/",
            "/books/ingest",
            "/chapters/",
            "/chapters/content/{chapter_id}",
            "/questions/",
            "/questions/generate",
            "/questions/export-pdf",
        ]
        for ep in expected_endpoints:
            self.assertIn(ep, route_paths)

        for literal in [
            "/books/?",
            "/books/ingest",
            "/chapters/?",
            "/chapters/content/",
            "/questions/?",
            "/questions/generate",
            "/questions/export-pdf",
        ]:
            self.assertIn(literal, self.js)

    def test_manual_generate_button_removed_and_chapter_tokens_rendered(self):
        self.assertNotIn("generateChapterBtn", self.html)
        self.assertNotIn("generateChapterBtn", self.js)
        self.assertIn("PDF Ingestion Tokens by Chapter", self.js)
        self.assertIn("ingestion tokens", self.js)

    def test_app_js_initial_render_and_bank_token_view_run_without_errors(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node binary not found on PATH")
        script = r"""
const fs = require('fs');
const vm = require('vm');
const appPath = process.argv[1];
const code = fs.readFileSync(appPath, 'utf8');

function makeElement(id) {
  const classes = new Set();
  return {
    id,
    value: '',
    textContent: '',
    innerHTML: '',
    href: '',
    disabled: false,
    open: true,
    files: [],
    dataset: {},
    style: {},
    classList: {
      add: (...cs) => cs.forEach((c) => classes.add(c)),
      remove: (...cs) => cs.forEach((c) => classes.delete(c)),
      toggle: (c, force) => {
        if (force === undefined) {
          if (classes.has(c)) classes.delete(c);
          else classes.add(c);
        } else if (force) classes.add(c);
        else classes.delete(c);
      },
      contains: (c) => classes.has(c),
    },
    addEventListener: () => {},
    setAttribute: () => {},
    getAttribute: () => null,
    removeAttribute: () => {},
    appendChild: () => {},
    querySelectorAll: () => [],
    querySelector: () => null,
    closest: () => null,
    focus: () => {},
  };
}

const elements = new Map();
const document = {
  documentElement: makeElement('html'),
  createElement: (tag) => makeElement(tag),
  getElementById: (id) => {
    if (!elements.has(id)) elements.set(id, makeElement(id));
    return elements.get(id);
  },
  querySelectorAll: () => [],
  addEventListener: () => {},
};
const storage = new Map();
const localStorage = {
  getItem: (k) => (storage.has(k) ? storage.get(k) : null),
  setItem: (k, v) => storage.set(k, String(v)),
};
const windowObj = {
  matchMedia: () => ({ matches: false }),
  addEventListener: () => {},
  location: { origin: 'http://127.0.0.1:8000', pathname: '/', search: '' },
};
const context = vm.createContext({
  window: windowObj,
  document,
  localStorage,
  console,
  navigator: { clipboard: { writeText: async () => {} } },
  fetch: async () => ({
    ok: true,
    status: 200,
    headers: { get: () => 'application/json' },
    json: async () => ({ status: 'success', data: [] }),
    text: async () => '{}',
  }),
  FormData: function FormData() {},
  URL,
  URLSearchParams,
  setTimeout,
  clearTimeout,
});
vm.runInContext(code, context, { filename: appPath });
vm.runInContext(`
  state.books = [{ id: 1, title: 'Maths', subject: 'Maths', grade: '9', input_tokens: 100, output_tokens: 50, cached_tokens: 20, total_tokens: 150 }];
  state.chaptersByBook[1] = [{ id: 10, book_id: 1, name: 'Ch 1', input_tokens: 80, output_tokens: 40, cached_tokens: 10, total_tokens: 120 }];
  state.qbFilters.bookId = '1';
  renderBankView();
  state.qbFilters.chapterId = '10';
  renderBankView();
`, context);
const usageHtml = elements.get('chapterUsagePanel').innerHTML;
if (!usageHtml.includes('PDF Ingestion Tokens by Chapter') || !usageHtml.includes('Ch 1')) {
  throw new Error('Expected ingestion token table to render for selected chapter');
}
vm.runInContext(`
  const corrupt =
    "How is the speed of sound ($v$), frequency ($\\nu$), and wavelength ($\\r{l}ambda$) related?\\n" +
    "A. $v = \\u000crac{\\nu}{\\nu}$\\n" +
    "B. $v = \\nu \\times \\nu$";
  const parsed = parseQuestionAndOptions(corrupt, 'mcq');
  if (!parsed.stem.includes('\\\\nu') || !parsed.stem.includes('\\\\lambda')) {
    throw new Error('Expected broken control chars in stem to be repaired: ' + JSON.stringify(parsed.stem));
  }
  if (!parsed.options || parsed.options.length !== 2 || !parsed.options[0].includes('\\\\frac{\\\\nu}{\\\\nu}') || !parsed.options[1].includes('\\\\times')) {
    throw new Error('Expected broken control chars in options to be repaired: ' + JSON.stringify(parsed.options));
  }
  const bareInline = renderInlineMarkdownHtml('Have \\\\text{₹}800 and $\\\\text{ m s}^{-1}$');
  if (!bareInline.includes('₹800') || bareInline.includes('\\\\text{₹}')) {
    throw new Error('Expected bare \\\\text{...} to unwrap outside math: ' + JSON.stringify(bareInline));
  }
  const bareBlock = renderMarkdownHtml('Save \\\\text{₹}250 monthly');
  if (!bareBlock.includes('₹250') || bareBlock.includes('\\\\text{₹}')) {
    throw new Error('Expected bare \\\\text{...} in block markdown to unwrap: ' + JSON.stringify(bareBlock));
  }
  const fixedSpacingSup = normalizeKatexExpr('60\\\\;^{\\\\circ}\\\\text{C}');
  if (fixedSpacingSup !== '60\\\\;{}^{\\\\circ}\\\\text{C}') {
    throw new Error('Expected spacing before superscript to insert empty base {}: ' + JSON.stringify(fixedSpacingSup));
  }
  const fixedTextMu = normalizeKatexExpr('20 \\\\text{ \\\\mu m}');
  if (fixedTextMu !== '20 \\\\text{ }\\\\mu\\\\text{m}') {
    throw new Error('Expected \\\\mu inside \\\\text{} to move to math mode: ' + JSON.stringify(fixedTextMu));
  }
  const fixedRupee = normalizeKatexExpr('\\\\rupee 500 + \\\\text{\\\\rupee}200');
  if (fixedRupee !== '\\\\text{₹}500 + \\\\text{₹}200') {
    throw new Error('Expected \\\\rupee to normalize to \\\\text{₹}: ' + JSON.stringify(fixedRupee));
  }
  const repairedEscapes = repairBrokenLatexControlChars(
    'Salary $\\\\text{\\\\u20b9}5,00,000$\\\\n\\\\nAnalyze $t_n$ and $\\\\nu \\\\neq 0$'
  );
  if (repairedEscapes !== 'Salary $\\\\text{₹}5,00,000$\\n\\nAnalyze $t_n$ and $\\\\nu \\\\neq 0$') {
    throw new Error('Expected \\\\u20b9 and literal \\\\n repair: ' + JSON.stringify(repairedEscapes));
  }
`, context);
"""
        proc = subprocess.run(
            [node, "-e", script, str(STATIC_DIR / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)


if __name__ == "__main__":
    unittest.main()
