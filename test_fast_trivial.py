"""Quick asks stay quick: no planner for the UI's empty-upload placeholder, no
final check for one-shot read-only turns, and fetch_page keeps page structure."""
from unittest.mock import patch

import agent as module
import tools
from test_agent_loop import FakeClient, make_agent


def test_placeholder_upload_text_does_not_trigger_planner():
    a = module.AIAgent(api_key="fake-key")
    assert a._should_analyze("hello, what can you do?", "No files uploaded") is False
    assert a._should_analyze("hello, what can you do?", "") is False
    assert a._should_analyze("hello, what can you do?", "report.pdf (12 KB)") is True


def test_simple_chat_makes_one_model_call():
    client = FakeClient([('text', 'Hi!')])
    a = make_agent(client)
    patch.stopall()
    a = module.AIAgent(api_key="fake-key")
    with patch.object(a, "_get_client", return_value=client), patch.object(a, "_log", lambda *x, **k: None):
        out = ""
        for out in a.chat_stream("what can you do for me?", uploaded_files_info="No files uploaded"):
            pass
    assert "Analyzing" not in out
    assert len(client.calls) == 1


def test_one_fetch_turn_skips_final_check():
    client = FakeClient([('tool', 'fetch_page', {'url': 'https://example.com'}), ('text', 'Heading is Example Domain')])
    a = make_agent(client)
    with patch.dict(module.TOOL_FUNCTIONS, {'fetch_page': lambda **kw: {'status': 'success', 'output': 'ok'}}), \
            patch.object(a, "_verify_final", return_value="FAIL\nx") as verify:
        out = ""
        for out in a.chat_stream("fetch example.com"):
            pass
    patch.stopall()
    assert verify.call_count == 0
    assert "Checking my answer" not in out


def test_fetch_page_text_keeps_headings_and_links():
    html = ("<html><body><h1>Example Domain</h1><p>This domain is for use in documentation "
            "examples without needing permission.</p><p><a href=\"https://iana.org/domains/example\">"
            "More information...</a></p></body></html>")
    text = tools._extract_page_text(html, "https://example.com")
    assert "# Example Domain" in text
    assert "iana.org/domains/example" in text


def test_page_headings_unescape_and_limit():
    html = "<h2>Q &amp; A</h2><h4>skip</h4>" + "".join(f"<h3>s{i}</h3>" for i in range(20))
    heads = tools._page_headings(html)
    assert heads[0] == (2, "Q & A")
    assert all(l in (1, 2, 3) for l, _ in heads)
    assert len(heads) == 12


def test_fetch_page_reports_title_and_structure():
    html = ("<html><head><title>Docs &amp; Guides</title></head><body><h1>Welcome</h1><h2>Install</h2>"
            "<p>" + "Some real paragraph text about installing the tool. " * 6 + "</p>"
            "<a href=\"/start\">Get started</a></body></html>")

    class FakeResp:
        status_code = 200
        encoding = "utf-8"
        def raise_for_status(self): pass
        def iter_bytes(self, chunk_size=0): yield html.encode()
        def __enter__(self): return self
        def __exit__(self, *a): return False

    with patch.object(tools, "safe_stream_get", return_value=FakeResp()):
        res = tools.fetch_page("https://docs.example.org/")
    assert res["status"] == "success"
    out = res["output"]
    assert "Title: Docs & Guides" in out
    assert "# Welcome" in out and "## Install" in out
    assert "https://docs.example.org/start" in out
