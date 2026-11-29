"""SSRF guard for tools that fetch URLs from inside the app process.

Every hop (including redirects) must resolve only to public addresses, so a
prompt-injected page cannot point the agent at localhost, private networks or
cloud metadata endpoints. Opt out for local testing with AGENT_ALLOW_PRIVATE_FETCH=1.
"""
import contextlib
import ipaddress
import os
import socket
from urllib.parse import urljoin, urlparse

MAX_REDIRECTS = 5


class BlockedURL(Exception):
    pass


def _allow_private() -> bool:
    return os.environ.get("AGENT_ALLOW_PRIVATE_FETCH", "").strip().lower() in ("1", "true", "yes", "on")


def check_public_url(url: str) -> None:
    """Raise BlockedURL unless url is http(s) and every resolved address is public."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise BlockedURL("URL must start with http:// or https:// and include a host")
    if _allow_private():
        return
    host = parts.hostname
    try:
        infos = socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        raise BlockedURL(f"Cannot resolve host {host}: {e}")
    if not infos:
        raise BlockedURL(f"Cannot resolve host {host}")
    for info in infos:
        addr = info[4][0].split("%")[0]
        ip = ipaddress.ip_address(addr)
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if not ip.is_global:
            raise BlockedURL(f"Blocked: {host} resolves to a non-public address ({ip}). "
                             "Fetching local or private network addresses is not allowed.")


@contextlib.contextmanager
def safe_stream_get(client, url: str, max_redirects: int = MAX_REDIRECTS):
    """client.stream('GET') that validates each hop. The client must have
    follow_redirects=False. Yields the final httpx response."""
    current = url
    for _ in range(max_redirects + 1):
        check_public_url(current)
        with client.stream("GET", current) as resp:
            if resp.is_redirect and resp.headers.get("location"):
                current = urljoin(current, resp.headers["location"])
                continue
            yield resp
            return
    raise BlockedURL("Too many redirects")
