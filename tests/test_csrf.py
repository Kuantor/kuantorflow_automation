"""A CSRF token on every request that changes data (kuantorflow#647).

Until #647 the only thing between another website and a signed-in learner's
cards was the session cookie's `SameSite=Lax`: one layer, which depends on the
browser and does nothing for a GET that changes state (`/logout`). Now every
POST, PUT, PATCH and DELETE must carry the session's token, as an
`X-CSRF-Token` header (`fetch`, through `static/js/csrf.js`) or a hidden
`csrf_token` field (forms, through `csrf_field()`), and one `before_request`
in `web.py` checks it.

The suite's clients send the token by themselves (`conftest.CsrfClient`), so
these tests turn it off with `csrf=False` where the check is the point.

What is derived rather than listed, so that the next route, form or page is
held to the rule without anybody remembering it:

* every route that accepts a changing method is refused without the token,
  except the names in `web.CSRF_EXEMPT`, each with its reason;
* every `method="POST"` form in `templates/` carries the field;
* every page that can post has the token and the fetch helper, because every
  page is built on `base.html`.
"""

import re
from pathlib import Path

import pytest
from werkzeug.routing import IntegerConverter

from conftest import KUANTORFLOW_PATH

import applog
import web

ROOT = Path(KUANTORFLOW_PATH)
TEMPLATES = ROOT / "templates"
CHANGING = {"POST", "PUT", "PATCH", "DELETE"}


def _changing_routes(app):
    """(endpoint, url, method) for every route that accepts a changing method."""
    out = []
    for rule in app.url_map.iter_rules():
        methods = (rule.methods or set()) & CHANGING
        if not methods or rule.endpoint == "static":
            continue
        values = {arg: 1 if isinstance(conv, IntegerConverter) else "x"
                  for arg, conv in rule._converters.items()}
        with app.test_request_context():
            from flask import url_for
            url = url_for(rule.endpoint, **values)
        out.append((rule.endpoint, url, sorted(methods)[0]))
    return out


def _lines(action_logs, name="requests"):
    path = action_logs / f"{name}.log"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


# --- the check ----------------------------------------------------------------

def test_every_changing_route_refuses_a_request_without_the_token(app_module, user_client):
    routes = _changing_routes(app_module.app)
    assert len(routes) >= 26, "the survey in #647 counted 26 POST routes"

    let_through = []
    for endpoint, url, method in routes:
        if endpoint in web.CSRF_EXEMPT:
            continue
        response = user_client.open(url, method=method, csrf=False)
        if response.status_code != 400:
            let_through.append((endpoint, response.status_code))
    assert let_through == [], "a changing route answered without a token"


def test_a_wrong_token_is_refused_and_the_right_one_accepted(user_client):
    user_client.get("/")
    with user_client.session_transaction() as session:
        token = session["csrf_token"]

    wrong = user_client.post("/settings", data={}, csrf=False,
                             headers={"X-CSRF-Token": token + "x"})
    assert wrong.status_code == 400

    right = user_client.post("/settings", data={}, csrf=False,
                             headers={"X-CSRF-Token": token})
    assert right.status_code != 400

    as_field = user_client.post("/settings", data={"csrf_token": token}, csrf=False)
    assert as_field.status_code != 400, "a form sends it as a hidden field"


def test_no_session_token_means_no_request_gets_through(client):
    """A visitor with no token yet cannot match one by sending an empty value."""
    response = client.post("/settings", csrf=False, headers={"X-CSRF-Token": ""})
    assert response.status_code == 400


def test_the_token_is_made_once_per_session_and_is_long(client):
    client.get("/")
    with client.session_transaction() as session:
        first = session["csrf_token"]
    client.get("/help")
    with client.session_transaction() as session:
        assert session["csrf_token"] == first, "a token per session, not per page"
    assert len(first) >= 32, "unguessable"


def test_a_json_route_is_refused_in_json_and_a_page_with_a_page(client):
    as_json = client.post("/lookup.json", json={"word": "loyal"}, csrf=False)
    assert as_json.status_code == 400 and as_json.is_json
    assert as_json.get_json().get("error")

    as_page = client.post("/settings", data={}, csrf=False)
    assert as_page.status_code == 400 and as_page.mimetype == "text/html"
    assert "reload" in as_page.get_data(as_text=True).lower(), \
        "the likely cause is a page left open across a sign-in: say what to do"


def test_a_refusal_is_logged_with_the_account_id_never_the_email(user_client, action_logs):
    user_client.post("/settings", data={}, csrf=False)

    refused = [l for l in _lines(action_logs) if "CSRF-REFUSED" in l]
    assert len(refused) == 1, _lines(action_logs)
    assert "endpoint=save_settings" in refused[0] and "reason=missing" in refused[0]
    assert "user_id=7" in refused[0]
    assert "@" not in refused[0]


# --- the exemptions -------------------------------------------------------------

def test_the_exemptions_are_exactly_the_named_ones_each_with_a_reason():
    assert set(web.CSRF_EXEMPT) == {"visit_ping"}
    assert all(isinstance(why, str) and len(why) > 20 for why in web.CSRF_EXEMPT.values())


def test_the_visit_ping_needs_no_token(client, monkeypatch):
    """`navigator.sendBeacon` cannot set a header, and a ping claims nothing (#598)."""
    response = client.post("/visit/ping", json={}, csrf=False)
    assert response.status_code != 400


# --- the pages ------------------------------------------------------------------

FORM = re.compile(r"<form\b[^>]*>", re.IGNORECASE | re.DOTALL)


def test_every_post_form_in_the_templates_carries_the_token():
    missing = []
    for path in sorted(TEMPLATES.glob("*.html")):
        text = path.read_text(encoding="utf-8")
        for match in FORM.finditer(text):
            if not re.search(r'method\s*=\s*"post"', match.group(0), re.IGNORECASE):
                continue
            body = text[match.end():text.find("</form>", match.end())]
            if "csrf_field()" not in body:
                line = text.count("\n", 0, match.start()) + 1
                missing.append(f"{path.name}:{line}")
    assert missing == []


def test_a_rendered_form_holds_the_sessions_token(user_client):
    page = user_client.get("/").get_data(as_text=True)
    with user_client.session_transaction() as session:
        token = session["csrf_token"]
    assert f'name="csrf_token" value="{token}"' in page


def test_the_page_carries_the_token_and_the_fetch_helper_before_any_script():
    base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    head = base[:base.index("</head>")]
    assert '<meta name="csrf-token" content="{{ csrf_token() }}">' in head
    assert "js/csrf.js" in head, "loaded in <head>, before any script can post"
    assert "<script" not in head.replace('<script src="{{ static_url(\'js/csrf.js\') }}"></script>', "")


# csrf.js run in node against a stub page: what each kind of fetch is sent with.
HELPER_RUN = r"""
const fs = require("fs");
const sent = [];
globalThis.window = globalThis;
window.location = { href: "https://kuantorflow.test/flashcards/Work", origin: "https://kuantorflow.test" };
window.fetch = (input, init) => { sent.push([input, init]); return Promise.resolve(); };
globalThis.document = { querySelector: (q) =>
    q === 'meta[name="csrf-token"]' ? { getAttribute: () => "tok-123" } : null };
eval(fs.readFileSync(process.argv[1], "utf8"));
const token = (i) => {
    const init = sent[i][1];
    return init && init.headers ? new Headers(init.headers).get("X-CSRF-Token") : null;
};
fetch("/saved.json", { method: "POST", body: "{}" });
fetch("/topics.json");
fetch("https://elsewhere.test/x", { method: "POST" });
fetch("/lookup.json", { method: "post", headers: { "Content-Type": "application/json" } });
fetch("/settings", { method: "POST", headers: { "X-CSRF-Token": "own" } });
fetch(new Request("https://kuantorflow.test/mykola/recap", { method: "POST" }));
const ct = new Headers(sent[3][1].headers).get("Content-Type");
console.log(JSON.stringify({
    post: token(0), get: token(1), other_origin: token(2), lowercase: token(3),
    kept_content_type: ct, own: token(4), request_object: token(5),
    body_kept: sent[0][1].body }));
"""


def test_the_fetch_helper_sends_the_header_on_every_changing_request():
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = ROOT / "static" / "js" / "csrf.js"
    out = subprocess.run([node, "-e", HELPER_RUN, str(script)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    seen = json.loads(out.stdout)

    assert seen["post"] == "tok-123", "a POST to this site carries the token"
    assert seen["lowercase"] == "tok-123", "the method is matched in any case"
    assert seen["request_object"] == "tok-123", "a Request object is covered too"
    assert seen["get"] is None, "a read sends nothing"
    assert seen["other_origin"] is None, "the token never leaves the site"
    assert seen["own"] == "own", "a header the caller set is left alone"
    assert seen["kept_content_type"] == "application/json", "other headers survive"
    assert seen["body_kept"] == "{}"


def test_every_page_that_posts_is_built_on_base_html():
    """The token and the helper live in base.html, so a page that posts by any
    other route would post without them."""
    posting = re.compile(r"""method\s*[:=]\s*["']post["']|sendBeacon""", re.IGNORECASE)
    stray = []
    for path in sorted(TEMPLATES.glob("*.html")):
        text = path.read_text(encoding="utf-8")
        if path.name == "base.html" or not posting.search(text):
            continue
        parent = re.search(r'{%\s*extends\s+"([^"]+)"', text)
        chain, seen = parent.group(1) if parent else None, set()
        while chain and chain != "base.html" and chain not in seen:
            seen.add(chain)
            nxt = re.search(r'{%\s*extends\s+"([^"]+)"',
                            (TEMPLATES / chain).read_text(encoding="utf-8"))
            chain = nxt.group(1) if nxt else None
        if chain != "base.html":
            stray.append(path.name)
    assert stray == []


def test_the_standalone_chat_page_sends_the_header(client, monkeypatch):
    """Mykola's own page is ai_agent's template, rendered here (chat.py)."""
    monkeypatch.setattr("chat.MYKOLA_AVAILABLE", True)
    page = client.get("/mykola/chat-page")
    if page.status_code == 404:
        pytest.skip("ai_agent is not checked out beside kuantorflow")
    html = page.get_data(as_text=True)
    with client.session_transaction() as session:
        token = session["csrf_token"]
    assert f"'X-CSRF-Token': \"{token}\"" in html


# --- signing out ----------------------------------------------------------------

def test_get_logout_no_longer_signs_anyone_out(user_client):
    response = user_client.get("/logout")
    with user_client.session_transaction() as session:
        assert session.get("user"), "a hidden <img src=/logout> must not sign out"
    page = response.get_data(as_text=True)
    assert response.status_code == 200
    assert re.search(r'<form[^>]*method="post"[^>]*action="/logout"|'
                     r'<form[^>]*action="/logout"[^>]*method="post"', page, re.I)
    assert 'name="csrf_token"' in page


def test_post_logout_signs_out(user_client):
    response = user_client.post("/logout")
    assert response.status_code == 302
    with user_client.session_transaction() as session:
        assert not session.get("user")


def test_the_sign_out_control_posts(user_client, monkeypatch):
    monkeypatch.setattr(web, "GOOGLE_AUTH_AVAILABLE", True)   # it renders only then
    monkeypatch.setattr("chat.MYKOLA_AVAILABLE", True)        # ...inside the widget
    page = user_client.get("/").get_data(as_text=True)
    assert ">Sign out</button>" in page
    assert 'href="/logout"' not in page, "a link is a GET"
    assert re.search(r'<form[^>]*action="/logout"[^>]*>', page)
