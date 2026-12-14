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
    assert "<title>Vox Sentinel</title>" in r.text
    assert 'href="/static/app.css"' in r.text and 'src="/static/app.js"' in r.text
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert r.headers["x-content-type-options"] == "nosniff"


def test_the_page_links_to_the_three_screens(client):
    html = client.get("/").text
    assert 'href="#/upload"' in html and 'href="#/history"' in html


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


# --------------------------------------------- no injection, no external URLs ----
@pytest.mark.parametrize("name", sorted(EXPECTED_FILES))
def test_static_files_have_no_html_injection_and_no_external_resources(name):
    found = scan((STATIC / name).read_text(encoding="utf-8"))
    assert found == [], f"{name} contains forbidden patterns: {found}"


def test_the_scanner_really_catches_bad_code():
    """Guard against a scan that always passes."""
    assert "innerHTML" in scan("box.innerHTML = name;")
    assert "insertAdjacentHTML" in scan("box.insertAdjacentHTML('beforeend', x)")
    assert "external URL (http/https)" in scan('<script src="https://cdn.example.com/x.js"></script>')
    assert "external URL (http/https)" in scan("fetch('http://example.com/api')")
    assert "protocol-relative URL" in scan('<script src="//cdn.example.com/x.js"></script>')
    assert "inline event attribute" in scan('<button onclick="go()">x</button>')
    assert "CSS @import" in scan("@import 'other.css';")
    assert "CSS url()" in scan("body { background: url(a.png); }")
    assert "eval()" in scan("eval(code)")
    assert scan("node.textContent = serverText;") == []


def test_html_loads_only_local_files():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    references = re.findall(r"""(?:src|href)\s*=\s*["']([^"']*)["']""", html)
    assert references, "the page should reference its CSS and JavaScript"
    for reference in references:
        assert reference.startswith(("/static/", "#", "data:,")), f"unexpected reference: {reference}"


def test_javascript_builds_links_only_to_screens_of_this_page_and_uses_text_only():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    # every link the script creates points at a #/ screen of this page (never at a server-supplied URL)
    hrefs = re.findall(r"href:\s*([`\"'])(.)", js)
    assert hrefs, "the script should create some links"
    assert all(char == "#" for _, char in hrefs), "a link is built from something other than a #/ route"
    # server text goes through text nodes: the helper must use textContent and append(), nothing else
    assert "node.textContent = value" in js and "node.append(child)" in js
    # ids from the server are checked before they are used in a link
    assert "ID_PATTERN = /^[0-9a-f]{24}$/" in js
    assert "fetch(" in js and js.count("fetch(") == 1  # one place makes requests, always to a relative path


def test_the_page_tells_the_user_to_wait_and_keeps_the_button_off_while_analysing():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert '"Analyzing…"' in js and "This can take about 20 seconds (about a minute the first time)." in js
    assert "Working for" in js                                                          # a clock shows the time passing
    assert "button.disabled = true" in js and "button.disabled = false" in js          # off while running, back on after a failure
    assert "The analysis could not be completed." in js and "Lost the connection to the server." in js   # friendly errors
    assert "That demo option is not available." in js                                  # the 400 of real mode


def test_a_slow_analysis_is_never_cut_off_by_the_page():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    for cutoff in ("AbortController", "AbortSignal", "signal:", "setTimeout"):
        assert cutoff not in js, f"the page must not cut a slow request short ({cutoff})"
    assert js.count("fetch(") == 1                                                      # one place makes requests: no options object with a timeout
    assert "fetch(path, options)" in js


def test_nothing_that_may_be_null_is_passed_to_replacechildren():
    """replaceChildren(null) shows the text "null" on the page (a real bug found in the browser): the optional notice is only added when it exists."""
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "parts.push(incompleteNotice(chosen))" not in js
    assert "const notice = incompleteNotice(chosen);" in js and "if (notice) parts.push(notice);" in js


def test_the_demo_box_is_hidden_in_real_mode_and_never_sent_there():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "demoBox.hidden = true" in js and 'info.mode === "real"' in js
    assert "const query = !real && select.value" in js                                  # no ?scenario= is sent to a server in real mode
    assert 'api("/health")' in js


def test_the_result_page_shows_the_real_fields_and_the_estimate_note():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "This is an estimate, not proof." in js
    for needed in ("Voice analysis", "Transcript", "Scam analysis", "Risk assessment", "Matched patterns", '"Why"', '"What to do"', "Score: "):
        assert needed in js
    for label in ("Likely genuine", "Likely synthetic", "Uncertain"):
        assert label in js
    assert "incompleteNotice" in js and "These parts were NOT completed" in js         # a failed part is named, not hidden


def test_javascript_only_fetches_relative_paths():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    paths = re.findall(r"api\(\s*([`\"'])(.)", js)
    assert paths and all(char == "/" for _, char in paths)


def test_the_html_has_no_inline_style_or_script_so_the_policy_holds():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"<script(?![^>]*\ssrc=)", html), "inline script found"
    assert not re.search(r"<style", html, re.IGNORECASE), "inline style block found"
    assert not re.search(r"\sstyle\s*=", html, re.IGNORECASE), "inline style attribute found"
