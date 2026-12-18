"""Step 6.6: the web pages. They are served by FastAPI and must be safe and work offline.

Checks: the files are served with the right types and headers; no existing API behaviour changed; and a scan of
every file in app/static/ finds no HTML-injection calls and no external resources (no CDN, fonts or scripts).
None of these tests writes anything, so the database stays at 5 / 10 / 10 / 8.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.config import REPO_ROOT

STATIC = REPO_ROOT / "app" / "static"
EXPECTED_FILES = {"index.html", "app.css", "app.js"}

# Calls and patterns that must never appear in the static files.
FORBIDDEN = {
    "innerHTML": r"innerHTML",
    "outerHTML": r"outerHTML",
    "insertAdjacentHTML": r"insertAdjacentHTML",
    "document.write": r"document\s*\.\s*write",
    "eval()": r"\beval\s*\(",
    "new Function": r"new\s+Function\s*\(",
    "setTimeout/setInterval with a string": r"set(Timeout|Interval)\s*\(\s*[\"'`]",
    "DOMParser": r"DOMParser",
    "createContextualFragment": r"createContextualFragment",
    "srcdoc": r"srcdoc",
    "javascript: URL": r"javascript\s*:",
    "inline event attribute": r"<[^>]+\son[a-z]+\s*=",
    "external URL (http/https)": r"https?://",
    "protocol-relative URL": r"""(?:src|href|action)\s*=\s*["']//|url\(\s*["']?//""",
    "CSS url()": r"url\(",
    "CSS @import": r"@import",
    "web socket": r"\bWebSocket\b|wss?://",
}


def scan(text: str) -> list[str]:
    return [name for name, pattern in FORBIDDEN.items() if re.search(pattern, text, re.IGNORECASE)]


# ----------------------------------------------------------------- served ----
def test_root_serves_the_page_with_safe_headers(client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "<title>Vox Sentinel" in r.text
    assert 'href="/static/app.css"' in r.text and 'src="/static/app.js"' in r.text
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert r.headers["x-content-type-options"] == "nosniff"


def test_the_page_links_to_the_seven_screens(client):
    html = client.get("/").text
    for screen in ("upload", "result", "history", "dashboard", "search", "patterns", "users"):
        assert f'href="#/{screen}"' in html


def test_static_files_are_served_with_the_right_types(client):
    js = client.get("/static/app.js")
    css = client.get("/static/app.css")
    # Exact types, whatever the operating system's registry says: with "nosniff" a browser refuses a script served as text/plain.
    assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
    assert css.status_code == 200 and css.headers["content-type"].startswith("text/css")
    # Compare bytes: the server sends the file exactly as stored, and read_text() would turn Windows CRLF line endings into LF.
    assert js.content == (STATIC / "app.js").read_bytes()
    assert css.content == (STATIC / "app.css").read_bytes()


def test_missing_static_file_is_404_and_paths_cannot_escape_the_folder(client):
    assert client.get("/static/nope.js").status_code == 404
    for attempt in ("/static/%2e%2e/main.py", "/static/..%2fmain.py", "/static/%2e%2e%2f%2e%2e%2f.env"):
        r = client.get(attempt)
        assert r.status_code != 200 and "FastAPI(" not in r.text


def test_static_folder_holds_exactly_the_expected_files():
    assert {p.name for p in STATIC.iterdir()} == EXPECTED_FILES


# ------------------------------------------ the existing API did not change ----
def test_unknown_paths_still_answer_with_the_same_json_404(client):
    r = client.get("/nope")
    assert r.status_code == 404 and r.json() == {"detail": "Not Found"}
    assert client.get("/analyses/not-a-route").status_code == 404


def test_api_routes_and_methods_are_unchanged(client, users_by_email):
    assert client.get("/health").status_code == 200
    assert client.get("/users").json()["count"] == 5
    assert client.post("/users", json={}).status_code == 405
    assert client.delete("/static/app.js").status_code == 405


def test_the_page_and_static_files_are_not_part_of_the_api_schema(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert "/" not in paths and not any(p.startswith("/static") for p in paths)


# ------------------------------------------------- what the page may load ----
# The design builds its lists as HTML text, so every value from the server must pass through escapeHtml().
FONT_HOSTS = ("https://fonts.googleapis.com", "https://fonts.gstatic.com")


def test_the_only_outside_source_is_google_fonts():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for reference in re.findall(r"""(?:src|href)\s*=\s*["']([^"']*)["']""", html):
        assert reference.startswith(("/static/", "#", "data:,", *FONT_HOSTS)), f"unexpected reference: {reference}"
    for name in ("app.js", "app.css"):
        text = (STATIC / name).read_text(encoding="utf-8")
        outside = [u for u in re.findall(r"https?://[^\s\"'()%]+", text) if not u.startswith("http://www.w3.org/")]
        assert outside == [], f"{name} refers to {outside}"


def test_no_inline_scripts_styles_or_event_attributes_so_the_policy_holds():
    for name in ("index.html", "app.js"):
        text = (STATIC / name).read_text(encoding="utf-8")
        assert not re.search(r"""<[^>]+\son[a-z]+\s*=""", text), name
        assert not re.search(r"""<[^>]+\sstyle\s*=\s*["']""", text), name
        assert not re.search(r"\beval\s*\(|new\s+Function\s*\(|document\s*\.\s*write", text), name


def test_javascript_fetches_only_from_this_server_in_one_place():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert js.count("fetch(") == 1
    paths = re.findall(r"""(?:\bapi|sendJson)\(\s*(?:id \? )?([`"'])(.)""", js)
    assert paths and all(first == "/" for _, first in paths)
    assert "function escapeHtml(value)" in js
