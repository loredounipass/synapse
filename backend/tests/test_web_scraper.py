import os
import sys
import unittest
from unittest.mock import patch, MagicMock

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.chat.config import FETCH_PAGE_TOOL, WEB_SEARCH_TOOL
from services.chat.context import resolve_request_context
from services.chat.tools import run_tool_call
from services.chat.web_scraper import (
    _html_to_clean_markdown,
    _extract_internal_links,
    _chunk_text,
    fetch_web_page,
)


class TestWebScraperAndTools(unittest.TestCase):
    def test_html_to_clean_markdown(self):
        raw_html = """
        <html>
            <head><title>Test Page</title><script>alert('noise')</script><style>.ad{color:red}</style></head>
            <body>
                <header><nav><a href="/home">Home</a></nav></header>
                <h1>Protocol Overview</h1>
                <p>Arbitrum Stylus allows writing smart contracts in Rust.</p>
                <h2>Key Features</h2>
                <ul>
                    <li>Blazing fast execution</li>
                    <li>WASM VM support</li>
                </ul>
                <footer><p>Copyright 2026</p></footer>
            </body>
        </html>
        """
        markdown = _html_to_clean_markdown(raw_html)
        self.assertIn("# Protocol Overview", markdown)
        self.assertIn("## Key Features", markdown)
        self.assertIn("- Blazing fast execution", markdown)
        self.assertIn("- WASM VM support", markdown)
        self.assertNotIn("alert('noise')", markdown)
        self.assertNotIn(".ad{color:red}", markdown)
        self.assertNotIn("Copyright 2026", markdown)

    def test_extract_internal_links(self):
        base_url = "https://docs.uniswap.org/contracts/v3/overview"
        sample_html = """
        <div>
            <a href="/contracts/v3/guides/swaps">Swaps Guide</a>
            <a href="/tokenomics">Tokenomics</a>
            <a href="https://twitter.com/uniswap">Twitter External</a>
            <a href="https://docs.uniswap.org/whitepaper.pdf">Whitepaper</a>
            <a href="/logo.png">Image Logo</a>
        </div>
        """
        links = _extract_internal_links(sample_html, base_url)
        paths = [l["path"] for l in links]
        self.assertIn("/contracts/v3/guides/swaps", paths)
        self.assertIn("/tokenomics", paths)
        # Twitter external should be omitted
        self.assertNotIn("https://twitter.com/uniswap", [l["url"] for l in links])
        # Image extension should be filtered
        self.assertNotIn("/logo.png", paths)

    def test_chunking(self):
        long_text = ("Paragraph one of the document.\n\n" * 50).strip()
        chunks = _chunk_text(long_text, chunk_size=500)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 600 for c in chunks))

    @patch("services.chat.tools.fetch_web_page")
    def test_run_tool_call_dispatch_fetch_web_page(self, mock_fetch):
        mock_fetch.return_value = {
            "url": "https://docs.arbitrum.io/stylus",
            "title": "Arbitrum Stylus Docs",
            "content": "# Stylus Overview\nWriting contracts in Rust.",
            "word_count": 450,
            "chunk_index": 0,
            "total_chunks": 1,
            "has_more": False,
        }

        result, meta = run_tool_call(
            "fetch_web_page",
            {"url": "https://docs.arbitrum.io/stylus", "subpath": "/overview"},
            prompt="analiza stylus",
            owner_id="test_user",
            current_session_id="session_123",
        )

        self.assertEqual(meta["tool"], "fetch_web_page")
        self.assertEqual(meta["url"], "https://docs.arbitrum.io/stylus")
        self.assertEqual(meta["word_count"], 450)
        self.assertEqual(meta["subpath"], "/overview")
        self.assertIn("Stylus Overview", result["content"])

    @patch("services.chat.context.get_trading_system_prompt", return_value="sys")
    @patch("services.chat.context.get_api_key", return_value="key")
    def test_web_search_enabled_injects_fetch_page_tool(self, _k, _p):
        ctx = resolve_request_context(
            prompt="busca informacion",
            model_key="nvidia-nemotron-super-vl",
            temperature=None,
            max_tokens=None,
            history=[],
            global_context="",
            indicator_data=None,
            intent="casual",
            web_search_enabled=True,
            streaming=True,
        )
        tool_names = [t["function"]["name"] for t in ctx["request_tools"]]
        self.assertIn("web_search", tool_names)
        self.assertIn("fetch_web_page", tool_names)


if __name__ == "__main__":
    unittest.main()
