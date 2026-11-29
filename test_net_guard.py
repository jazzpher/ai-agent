import httpx
import pytest
from unittest.mock import patch

import net_guard
import tools
from net_guard import BlockedURL, check_public_url, safe_stream_get


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:7860/", "http://localhost/", "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.5/", "http://192.168.1.1/", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
    "http://0.0.0.0/", "file:///etc/passwd", "ftp://example.com/", "http:///nohost",
])
def test_private_and_odd_urls_blocked(url):
    with pytest.raises(BlockedURL):
        check_public_url(url)


def test_public_ip_allowed():
    check_public_url("https://93.184.216.34/")


def test_override_env_allows_private(monkeypatch):
    monkeypatch.setenv("AGENT_ALLOW_PRIVATE_FETCH", "1")
    check_public_url("http://127.0.0.1/")


def test_hostname_resolving_private_is_blocked():
    fake = [(2, 1, 6, "", ("10.1.2.3", 80))]
    with patch.object(net_guard.socket, "getaddrinfo", return_value=fake):
        with pytest.raises(BlockedURL):
            check_public_url("http://innocent.example/")


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def test_redirect_to_metadata_is_blocked():
    def handler(request):
        if request.url.host == "93.184.216.34":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})
        return httpx.Response(200, text="secret")
    with pytest.raises(BlockedURL):
        with safe_stream_get(_client(handler), "http://93.184.216.34/") as r:
            pass


def test_public_redirect_followed():
    def handler(request):
        if request.url.path == "/a":
            return httpx.Response(302, headers={"location": "/b"})
        return httpx.Response(200, text="ok")
    with safe_stream_get(_client(handler), "http://93.184.216.34/a") as r:
        r.read()
        assert r.text == "ok"


def test_redirect_loop_stops():
    def handler(request):
        return httpx.Response(302, headers={"location": "/again"})
    with pytest.raises(BlockedURL):
        with safe_stream_get(_client(handler), "http://93.184.216.34/") as r:
            pass


def test_fetch_page_and_download_file_report_blocked(tmp_path):
    out = tools.fetch_page("http://127.0.0.1:7860/")
    assert out["status"] == "blocked" and "non-public" in out["output"]
    out = tools.download_file("http://169.254.169.254/x", filename="x.txt")
    assert out["status"] == "blocked"
