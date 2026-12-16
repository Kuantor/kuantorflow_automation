"""A failed AI call shows the learner a sentence, never the raw error (kuantorflow#664).

Found when the API key was revoked. A word lookup on the home page then
printed Anthropic's exception verbatim: status code, error type, the header
name and a request id. The catch-all around the lookup and the notes upload
did `message = f"Error: {e}"`. Mykola had a milder form of the same bug: his
error mapping, written for a developer running the agent standalone, told the
learner to "set your key in the ai_agent .env".

Four pieces, each guarded here:

* **The lookup degrades.** The Claude translator's failure is a provider
  failure like any other, so the lookup falls through to #349's dictionary-only
  card and its existing notice, instead of escaping as an exception. Tested
  through the real `_claude_dictionary()` with a stub SDK, because stubbing the
  translator itself would skip the line that was broken.
* **The catch-all keeps only messages written for the learner.**
  `parsers.LearnerError` carries those, so "Unsupported notes format" still
  arrives. Anything else, a database error included, becomes one plain sentence
  and goes to the log.
* **`billing` recognises a rejected key**, next to the exhausted balance it
  already recognised (#99). Neither is fixed by trying again, so both name the
  person who can fix it.
* **Mykola's chat** answers in the same words and writes one line to
  `mykola.log`. Before this, an API failure in the chat was not logged anywhere.

`anthropic` is not installed in this venv, so the errors are plain exceptions
carrying the real wording and status code, and detection is by those, as
billing.py already does for the balance.
"""

import json
import sys
import types

import pytest

import billing
import parsers
import textgen


# What Anthropic returned on 15 Dec 2026 for a revoked key, request id replaced.
REJECTED = ("Error code: 401 - {'type': 'error', 'error': {'type': "
            "'authentication_error', 'message': 'invalid x-api-key'}, "
            "'request_id': 'req_test0000000000000000'}")

# What a learner must never see, whichever sentence replaces it.
RAW = ("Error code", "x-api-key", "request_id", "authentication_error",
       "ANTHROPIC_API_KEY", ".env")

DEFS = {"noun": ["a person who studies a subject in detail"]}
EXAMPLES = {"noun": ["a classical scholar"]}


class _StatusError(Exception):
    """The shape of the SDK's `APIStatusError`: a message and a status code."""

    def __init__(self, message, status_code):
        super().__init__(message)
        self.status_code = status_code


def _rejected():
    return _StatusError(REJECTED, 401)


def _no_raw_error(text):
    leaked = [fragment for fragment in RAW if fragment in text]
    assert not leaked, f"the learner was shown {leaked}"


@pytest.fixture()
def rejected_sdk(monkeypatch):
    """A stub `anthropic` whose every call is refused as a revoked key is."""
    class _Messages:
        def create(self, **kwargs):
            raise _rejected()

    class _Client:
        def __init__(self, *a, **k):
            self.messages = _Messages()

    monkeypatch.setitem(sys.modules, "anthropic",
                        types.SimpleNamespace(Anthropic=_Client))


@pytest.fixture()
def oxford(monkeypatch):
    monkeypatch.setattr(parsers, "_fetch_oxford_entry",
                        lambda word: (DEFS, EXAMPLES))


def _look_up(client, word="scholar"):
    return client.post("/", data={"action": "parse_word", "word": word,
                                  "topic": "Education"},
                       follow_redirects=True).get_data(as_text=True)


def _log(directory, name):
    path = directory / f"{name}.log"
    return path.read_text(encoding="utf-8") if path.exists() else ""


# --- the lookup degrades ---------------------------------------------------

def test_a_rejected_key_gives_a_dictionary_only_card(rejected_sdk, oxford):
    """The bug itself: the translator's exception escaped `lookup_word()`,
    which catches only the exception types the scraped providers raised."""
    cards = parsers.lookup_word("scholar", translator="claude",
                                explanatory_dictionary="oxford")

    assert len(cards) == 1
    assert cards[0]["explanation_en"] == DEFS["noun"][0]
    assert not cards[0].get("translation_ukr")
    assert not cards[0].get("translation_rus")


def test_the_page_says_the_translators_are_down_and_nothing_raw(
        user_client, saved, rejected_sdk, oxford):
    body = _look_up(user_client)

    _no_raw_error(body)
    assert "No translation service is answering" in body, \
        "the learner should get #349's notice, which says what to do next"


def test_the_rejection_is_still_in_the_log(action_logs, rejected_sdk, oxford):
    """Readable for the learner must not mean invisible for the admin."""
    parsers.lookup_word("scholar", translator="claude",
                        explanatory_dictionary="oxford")

    assert "invalid x-api-key" in _log(action_logs, "dict")


# --- the catch-all ---------------------------------------------------------

def test_an_unexpected_failure_is_one_plain_sentence(
        user_client, saved, monkeypatch):
    """A database error is the likeliest thing to land here, and its text
    names the account and the host (app.py says the same about `/db/test`)."""
    def explode(*args, **kwargs):
        raise RuntimeError("Access denied for user 'kf'@'db.internal.example'")

    monkeypatch.setattr(parsers, "lookup_word", explode)
    body = _look_up(user_client)

    assert "db.internal.example" not in body
    assert "Access denied" not in body
    assert "could not be done just now" in body.casefold()


def test_a_rejected_key_reaching_the_catch_all_names_who_to_tell(
        user_client, saved, monkeypatch):
    """If the key error escapes some other way, it is still the admin's
    problem, and the sentence says so instead of 'try again'."""
    def explode(*args, **kwargs):
        raise _rejected()

    monkeypatch.setattr(parsers, "lookup_word", explode)
    body = _look_up(user_client)

    _no_raw_error(body)
    assert billing.SUPPORT_EMAIL in body


def test_a_message_written_for_the_learner_still_arrives(
        user_client, saved, monkeypatch):
    """The half that a blanket fix would break: some messages *are* written
    for the reader, and they say something the generic sentence cannot."""
    monkeypatch.setattr(parsers, "_claude_dictionary", lambda word, code: {})
    monkeypatch.setattr(parsers, "_fetch_oxford_entry",
                        lambda word: ({}, {}))
    body = _look_up(user_client, "qwzxv")

    assert "Could not look up" in body
    assert "no translation service answered" in body


def test_a_damaged_file_says_so_rather_than_try_again(user_client, saved):
    """Before #664 this printed the zip library's own sentence; with only the
    generic one it would tell the learner to retry a file that fails the same
    way every time."""
    import io

    body = user_client.post(
        "/",
        data={"action": "upload_notes", "topic": "vocab",
              "notes_file": (io.BytesIO(b"not a zip at all"), "notes.docx")},
        content_type="multipart/form-data",
        follow_redirects=True,
    ).get_data(as_text=True)

    assert "could not be read as .docx" in body
    assert "File is not a zip file" not in body


def test_the_learner_errors_are_still_value_errors():
    """Callers that catch `ValueError` around these raises keep working."""
    assert issubclass(parsers.LearnerError, ValueError)


# --- billing recognises a rejected key -------------------------------------

@pytest.mark.parametrize("error", [
    _StatusError(REJECTED, 401),
    _StatusError("Error code: 403 - {'type': 'error', 'error': {'type': "
                 "'permission_error', 'message': 'not allowed'}}", 403),
    Exception(REJECTED),
    _StatusError("Unauthorized", 401),
], ids=["401", "403", "text only", "status only"])
def test_a_rejected_key_is_recognised(error):
    assert billing.key_rejected(error) is True


@pytest.mark.parametrize("error", [
    Exception("Connection error."),
    _StatusError("overloaded_error: the model is temporarily overloaded", 529),
    _StatusError("Your credit balance is too low", 400),
    None,
], ids=["network", "overloaded", "credit", "none"])
def test_everything_else_is_not_a_rejected_key(error):
    """Blaming the key for a timeout would send the owner to rotate a key
    that works."""
    assert billing.key_rejected(error) is False


def test_the_key_notice_says_who_to_tell_and_not_to_retry():
    notice = billing.key_notice()
    assert billing.SUPPORT_EMAIL in notice
    assert "trying again will not help" in notice.casefold()
    _no_raw_error(notice)


def test_a_generated_text_that_failed_on_the_key_says_so():
    """`textgen` asks `failure_notice()`, so it gets the new case for free;
    pinned because that is the claim this ticket makes about it."""
    def explode(*args, **kwargs):
        raise _rejected()

    result = textgen.generate(["resign"], "", 60, ask=explode)
    assert result["error"] == billing.key_notice()


# --- Mykola ----------------------------------------------------------------

@pytest.fixture()
def failing_mykola(app_module, monkeypatch):
    """Mykola available and allowed, and every model call refused."""
    monkeypatch.setattr("chat.MYKOLA_AVAILABLE", True)
    monkeypatch.setattr("utils.claim_action",
                        lambda *a, **k: (True, 0))
    monkeypatch.setattr("utils.claim_anonymous_message",
                        lambda *a, **k: (True, 1))
    failure = {"error": _rejected()}

    def answer(question, history):
        raise failure["error"]

    class _Agent:
        def stream_answer(self, question, history, **kwargs):
            raise failure["error"]
            yield  # pragma: no cover - makes this a generator

    monkeypatch.setattr("chat._agent_answer", answer)
    monkeypatch.setattr("chat.get_mykola", _Agent)
    return failure


def _stream_error(response):
    events = [json.loads(line[len("data: "):])
              for line in response.get_data(as_text=True).splitlines()
              if line.startswith("data: ")]
    errors = [e for e in events if e.get("type") == "error"]
    assert errors, f"no error event in {events}"
    return errors[0]["error"]


def test_the_chat_names_who_to_tell_when_the_key_is_rejected(
        user_client, failing_mykola):
    r = user_client.post("/mykola/chat", json={"question": "hello"})

    message = r.get_json()["error"]
    _no_raw_error(message)
    assert message == billing.key_notice()


def test_the_stream_says_the_same(user_client, failing_mykola):
    r = user_client.post("/mykola/chat/stream", json={"question": "hello"})

    message = _stream_error(r)
    _no_raw_error(message)
    assert message == billing.key_notice()


@pytest.mark.parametrize("path", ["/mykola/chat", "/mykola/chat/stream"])
def test_any_other_api_error_is_a_plain_sentence(
        user_client, failing_mykola, path):
    """A 400's text used to go to the learner verbatim."""
    failing_mykola["error"] = _StatusError(
        "Error code: 400 - {'type': 'error', 'error': {'type': "
        "'invalid_request_error', 'message': 'messages: text content blocks "
        "must be non-empty'}}", 400)
    r = user_client.post(path, json={"question": "hello"})

    message = (r.get_json()["error"] if path == "/mykola/chat"
               else _stream_error(r))
    assert "invalid_request_error" not in message
    assert "content blocks" not in message
    assert "Mykola could not answer just now" in message


@pytest.mark.parametrize("path", ["/mykola/chat", "/mykola/chat/stream"])
def test_the_chat_failure_is_logged(user_client, failing_mykola,
                                    action_logs, path):
    """Before #664 an API error in the chat was logged nowhere: the mapped
    reply skipped the logger, which only saw the non-API failures."""
    user_client.post(path, json={"question": "hello"}).get_data()

    line = [l for l in _log(action_logs, "mykola").splitlines()
            if "CHAT-FAILED" in l]
    assert line, "no CHAT-FAILED line in mykola.log"
    assert "invalid x-api-key" in line[-1]


# --- an empty key in .env ---------------------------------------------------

def test_an_empty_key_counts_as_no_key(monkeypatch):
    """`ANTHROPIC_API_KEY=` with nothing after it, as the line is left when the
    key is deleted but the name is not. python-dotenv sets that to "", and every
    check that decides whether a paid feature is offered must read "" as absent:
    the translator list, the generation panels and the Quiz's verdict call."""
    import web

    monkeypatch.setenv("ANTHROPIC_API_KEY", "")

    assert "claude" not in [t.slug for t in parsers.available_translators()]
    assert web._generation_available() is False


def test_an_empty_key_gives_a_dictionary_only_card_without_calling_claude(
        monkeypatch, oxford):
    """The lookup must not even try: with the key empty, a call would be a
    401 at best."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")

    def must_not_be_called(word, code):
        raise AssertionError("Claude was called with an empty key")

    monkeypatch.setattr(parsers, "_claude_dictionary", must_not_be_called)
    cards = parsers.lookup_word("scholar", translator="claude",
                                explanatory_dictionary="oxford")

    assert len(cards) == 1
    assert not cards[0].get("translation_ukr")
