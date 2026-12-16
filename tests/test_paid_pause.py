"""One switch pauses every feature that calls the Anthropic API (kuantorflow#663).

`PAID_PAUSED=1` in `kuantorflow/.env`, then a reload: no deploy, no schema
change, and the key stays where it is (Anton's decision on #663, 16 Dec 2026).
Until this, the only lever was removing the key, which lives in two `.env`
files and left Mykola on the page, failing every message.

What is guarded here:

* **The switch** reads the usual truthy spellings and nothing else.
* **One question, `billing.claude_available()`**: key present *and* not
  paused. Every paid path asks it, directly or through
  `web._generation_available()`: the translator list, the glued-translation
  split, the Quiz's verdict call, the reader and the topic builder.
* **Mykola** is off on the page and refused on the server, before any quota
  is claimed. Hiding him is presentation; the refusal is what holds.
* **The banner** is on every page while paused and on none otherwise, and it
  names what is off.
* **Everything free is unchanged**: a word lookup still makes a card from the
  dictionary.
"""

import sys
import types

import pytest
from markupsafe import escape

import billing
import parsers
import web

from test_close_answers import quiz, _post  # noqa: F401 - fixture reuse


DEFS = {"noun": ["a person who studies a subject in detail"]}
EXAMPLES = {"noun": ["a classical scholar"]}


@pytest.fixture()
def paused(monkeypatch):
    """The switch on. The key stays set (the autouse `translator_key`), which
    is the point: pausing must not depend on removing it."""
    monkeypatch.setenv("PAID_PAUSED", "1")


@pytest.fixture()
def oxford(monkeypatch):
    monkeypatch.setattr(parsers, "_fetch_oxford_entry",
                        lambda word: (DEFS, EXAMPLES))


@pytest.fixture()
def no_claude(monkeypatch):
    """Any attempt to reach Claude fails the test, however it is made."""
    def refuse(*args, **kwargs):
        raise AssertionError("Claude was called while paused")

    monkeypatch.setattr(parsers, "_claude_dictionary", refuse)
    monkeypatch.setitem(sys.modules, "anthropic",
                        types.SimpleNamespace(Anthropic=refuse))


# --- the switch ------------------------------------------------------------

@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on", " 1 "])
def test_the_switch_reads_the_usual_spellings(monkeypatch, value):
    monkeypatch.setenv("PAID_PAUSED", value)
    assert billing.paused() is True


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off"])
def test_anything_else_is_not_paused(monkeypatch, value):
    """`PAID_PAUSED=0` is how the runbook says to resume, so it must mean it."""
    monkeypatch.setenv("PAID_PAUSED", value)
    assert billing.paused() is False


def test_no_switch_at_all_is_not_paused(monkeypatch):
    monkeypatch.delenv("PAID_PAUSED", raising=False)
    assert billing.paused() is False


def test_claude_is_available_only_with_a_key_and_no_pause(monkeypatch):
    monkeypatch.delenv("PAID_PAUSED", raising=False)
    assert billing.claude_available() is True

    monkeypatch.setenv("PAID_PAUSED", "1")
    assert billing.claude_available() is False

    monkeypatch.delenv("PAID_PAUSED")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert billing.claude_available() is False


# --- every paid path asks it -----------------------------------------------

def test_generation_is_off(paused):
    """The reader and the topic builder, and their panels, all ask this."""
    assert web._generation_available() is False


def test_claude_is_not_offered_as_a_translator(paused):
    assert "claude" not in [t.slug for t in parsers.available_translators()]


def test_a_lookup_makes_a_dictionary_card_without_calling_claude(
        paused, oxford, no_claude):
    """The open question on #663, answered as #664 answered a failure: the
    translations are missing, the dictionary's card is still made, and #349's
    notice says to look the word up again later."""
    cards = parsers.lookup_word("scholar", translator="claude",
                                explanatory_dictionary="oxford")

    assert len(cards) == 1
    assert cards[0]["explanation_en"] == DEFS["noun"][0]
    assert not cards[0].get("translation_ukr")


def test_an_upload_keeps_glued_translations_whole_without_calling_claude(
        paused, monkeypatch):
    """Recorded rather than refused: the split catches every exception and
    falls back to the same answer, so a stub that raised would pass whether
    the call was made or not."""
    made = []
    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(
        Anthropic=lambda *a, **k: made.append("client")))

    assert parsers._split_glued_translations(["домдомівка"]) == {
        "домдомівка": ["домдомівка"]}
    assert made == [], "a Claude client was built while paused"


def test_the_quiz_marks_by_the_exact_rule_without_calling_claude(
        quiz, monkeypatch):
    """Rather than reusing the fixture above: `quiz` already depends on the
    signed-in client, and the switch has to be on before the request."""
    monkeypatch.setenv("PAID_PAUSED", "1")

    body = _post(quiz, a1="пригнічений")

    assert quiz.state.calls == [] and quiz.state.claims == []
    assert "Score: 0 / 1" in body


@pytest.mark.parametrize("path", ["/topics/generate"])
def test_a_generation_route_refuses_a_request_made_by_hand(
        user_client, paused, path):
    assert user_client.get(path).status_code == 404


# --- Mykola ----------------------------------------------------------------

@pytest.fixture()
def mykola(app_module, monkeypatch):
    """Mykola installed and every model call and quota claim recorded."""
    monkeypatch.setattr("chat.MYKOLA_AVAILABLE", True)
    seen = {"model": 0, "claims": 0}

    def answer(question, history):
        seen["model"] += 1
        return {"response": "Indeed.", "history": history, "sources": []}

    def claim(*args, **kwargs):
        seen["claims"] += 1
        return True, 0

    class _Agent:
        def stream_answer(self, question, history, **kwargs):
            seen["model"] += 1
            yield "done", {"response": "Indeed.", "history": [], "sources": []}

        def recap(self, logs, **kwargs):
            seen["model"] += 1
            return "A recap."

    monkeypatch.setattr("chat._agent_answer", answer)
    monkeypatch.setattr("chat.get_mykola", _Agent)
    monkeypatch.setattr("utils.claim_action", claim)
    monkeypatch.setattr("utils.claim_anonymous_message",
                        lambda *a, **k: (claim()[0], 1))
    return seen


def test_the_widget_is_not_on_the_page(user_client, mykola, paused):
    assert 'id="mykola-launcher"' not in user_client.get("/").get_data(as_text=True)


def test_the_widget_is_back_when_the_pause_ends(user_client, mykola):
    """The other half: a switch that hid Mykola for good would pass the test
    above."""
    assert 'id="mykola-launcher"' in user_client.get("/").get_data(as_text=True)


@pytest.mark.parametrize("path", ["/mykola/chat", "/api/chat",
                                  "/mykola/chat/stream"])
def test_the_chat_refuses_before_any_model_call_or_quota(
        user_client, mykola, paused, path):
    r = user_client.post(path, json={"question": "hello"})

    assert r.status_code == 503
    assert r.get_json()["error"] == billing.paused_notice()
    assert mykola == {"model": 0, "claims": 0}


@pytest.fixture()
def past_chats(monkeypatch):
    """Something to recap, and no goodbye said today: without both the route
    answers before it reaches the model, paused or not."""
    monkeypatch.setattr("chat._read_user_logs",
                        lambda **kwargs: "Q: what does brittle mean?\nA: Easily broken.")
    monkeypatch.setattr("chat._said_farewell_today", lambda: False)


def test_a_requested_recap_is_made_when_not_paused(user_client, mykola,
                                                   past_chats):
    """The control for the test below: this setup does reach the model."""
    r = user_client.post("/mykola/recap", json={"requested": True})

    assert r.get_json().get("recap") == "A recap."
    assert mykola["model"] == 1


def test_a_requested_recap_is_not_made(user_client, mykola, past_chats, paused):
    r = user_client.post("/mykola/recap", json={"requested": True})

    assert r.get_json().get("recap") is None
    assert mykola["model"] == 0


def test_the_chat_page_is_not_served(user_client, mykola, paused):
    assert user_client.get("/mykola/chat-page").status_code == 404


def test_a_refused_message_is_logged(user_client, mykola, paused, action_logs):
    """A pause should show in the logs as a pause, not as silence."""
    user_client.post("/mykola/chat", json={"question": "hello"})

    log = (action_logs / "mykola.log").read_text(encoding="utf-8")
    assert "PAUSED" in log and "feature=chat" in log


# --- the banner ------------------------------------------------------------

@pytest.mark.parametrize("path", ["/", "/progress", "/help"])
def test_the_banner_is_on_every_page_while_paused(user_client, paused, path):
    body = user_client.get(path).get_data(as_text=True)

    assert "paused-banner" in body
    assert str(escape(billing.paused_notice())) in body, \
        "the banner should carry the notice, as Jinja escapes it"


def test_the_banner_is_gone_when_the_pause_ends(user_client):
    assert "paused-banner" not in user_client.get("/").get_data(as_text=True)


def test_the_notice_names_what_is_off_and_what_still_works():
    """#663 asked for exactly this, rather than 'everything else works'."""
    notice = billing.paused_notice()
    for feature in ("Mykola", "Generate a text", "topic builder",
                    "translations", "Quiz"):
        assert feature in notice, feature
    assert "deck" in notice and "games" in notice
