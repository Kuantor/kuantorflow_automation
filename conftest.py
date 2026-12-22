"""
Shared fixtures for the KuantorFlow test suite.

The app-level tests import the Flask app from the kuantorflow repository
(path from KUANTORFLOW_PATH in .env, defaulting to a sibling checkout)
and stub out the database and external services — they run fully offline
and never write anywhere.
"""

import os
import re
import sys
from collections import Counter
from pathlib import Path

import pytest
from dotenv import load_dotenv
from flask.testing import FlaskClient

load_dotenv(Path(__file__).with_name(".env"))

KUANTORFLOW_PATH = os.environ.get(
    "KUANTORFLOW_PATH",
    str(Path(__file__).resolve().parent.parent.parent / "kuantorflow"),
)
sys.path.insert(0, KUANTORFLOW_PATH)

# The app refuses to start without a signing key (kuantorflow#445), and that
# refusal happens at import -- long before any fixture could set one. It is
# `setdefault`, not an assignment: a real key in this repo's .env still wins,
# which is what the live-site tests want.
os.environ.setdefault("SECRET_KEY", "test-signing-key-never-deployed")
# The console one-offs live in `scripts/` since kuantorflow#442 -- this suite
# imports five of them by bare name (`import seed_words`), and the app itself
# never does, so their directory goes on the path beside the repo root rather
# than instead of it.
sys.path.insert(1, str(Path(KUANTORFLOW_PATH) / "scripts"))

# There is no keyword any more (kuantorflow#199). `TEST_KEYWORD` and the
# `keyword` fixture are kept as constants so that the handful of tests naming
# them still import; nothing in the app reads either one.
TEST_KEYWORD = "test-keyword"

# The curriculum section #215 creates empty and #203 will fill. Named here
# because tests assert on it by name and it is spelled with an en dash.
CURRICULUM_SECTION = "B2–C1 Conversational Topics"


def browse_panel(body):
    """The `#browse-topics` block of the index page, as it was rendered.

    **Scoping this block is not optional.** The games panel deliberately reuses
    `.topic-tiles` / `.topic-tile` (kuantorflow#233), so a page-wide search for
    a tile finds five activities alongside the deck's topics — which is why
    four different files had grown their own way of cutting this block out.

    Every one of them ended it at the typed topic box's `</form>`, and
    kuantorflow#290 removed the box. One helper now, matching the block's own
    closing tag by counting depth.

    Raw HTML rather than a parsed node, because several tests assert on the
    markup itself — a valueless `open` attribute, an escaped `data-section` —
    and re-serialising through BeautifulSoup rewrites both (`open` becomes
    `open=""`, `&#39;` becomes `'`), so the tests would be asserting against
    the parser rather than against the page.
    """
    marker = body.index('id="browse-topics"')
    start = body.rindex("<div", 0, marker)
    depth = 0
    for tag in re.finditer(r"<(/?)div\b", body[start:]):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            return body[start:start + tag.end() + 1]
    raise AssertionError("#browse-topics is never closed")


def in_other(topics):
    """`get_topics_by_section()`'s shape, with `topics` filed under 'Other'.

    What a real database looks like today (kuantorflow#218): every topic is in
    'Other', and the curriculum section exists but is empty. Tests that only
    care *that* some topics reach the page use this rather than spelling the
    grouping out, and get the empty-section heading exercised for free.
    """
    return [(CURRICULUM_SECTION, []), ("Other", list(topics))]


@pytest.fixture()
def stub_deck(app_module, monkeypatch):
    """Point every card and topic read at an in-memory deck (#69).

    One place that knows *what stubbing a deck means*, because the three game
    test files had each grown their own and the copies were drifting: the same
    three app functions, patched with slightly different signatures, so a stub
    that no longer matched the real function was noticed only by its own file.

    Call it with what a test needs:

        stub_deck(cards=CARDS)                 topics inferred from the cards
        stub_deck(topics=[("Work", 20)])       named topics, no cards
        stub_deck(cards=CARDS, sections=...)   grouping spelled out in full

    **Counts are inferred from the cards unless given**, which is the other
    thing the copies kept getting wrong — a hand-written count beside a card
    list is a second source of truth for the same fact, and only the page
    notices when they disagree.

    `sections` takes `get_topics_by_section()`'s full shape for the tests that
    care about grouping and order; without it the topics are filed under
    'Other' by `in_other()`, which is what a real database looks like today.

    Returns the card list it installed, so a test can read ids off it.
    """
    def install(cards=(), topics=None, sections=None):
        cards = [dict(card) for card in cards]
        if sections is None:
            if topics is None:
                counts = Counter(card["topic"] for card in cards
                                 if card.get("topic"))
                topics = sorted(counts.items())
            sections = in_other(topics)
        # Copied per call so a test that mutates what it got back cannot
        # change what the next read returns.
        _stub_everywhere(
            monkeypatch, app_module, "get_topics_by_section",
            lambda owner_id=None, alphabetical=False, **kw: [(name, list(pairs)) for name, pairs in sections])
        _stub_everywhere(
            monkeypatch, app_module, "get_flashcards_by_topics",
            lambda topics_, owner_id=None, **kw: [dict(c) for c in cards])
        _stub_everywhere(
            monkeypatch, app_module, "get_flashcards_by_topic",
            lambda topic, owner_id=None, **kw: [dict(c) for c in cards])
        return cards

    return install


@pytest.fixture(autouse=True)
def translator_key(monkeypatch):
    """A configured translation provider, as every real deployment has.

    Since kuantorflow#353 the Settings panel lists only providers whose key is
    present, and `lookup_word()` degrades to a dictionary-only card when none
    is (#349). Both are correct and neither is the state most tests mean to
    exercise, so the suite runs as a configured deployment; a test that wants
    the unconfigured one clears this with `monkeypatch.delenv`.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-never-used")


@pytest.fixture(autouse=True)
def settings_dir(tmp_path, monkeypatch):
    """Redirect the settings store to a per-test temp directory.

    Autouse because the store creates a config file on first read (#86), so
    any test that renders a page would otherwise write into the real
    kuantorflow checkout's settings/ directory."""
    import settings_store

    directory = tmp_path / "settings"
    monkeypatch.setattr(settings_store, "SETTINGS_DIR", directory)
    return directory


@pytest.fixture(autouse=True)
def action_logs(tmp_path, monkeypatch):
    """Redirect the action logs (kuantorflow#30) to a per-test temp directory.

    Autouse for the same reason as settings_dir: any test that saves a card,
    looks a word up or uploads a file writes a log line, which would otherwise
    land in the real kuantorflow checkout's logs/ directory."""
    import applog

    directory = tmp_path / "logs"
    monkeypatch.setattr(applog, "LOGS_DIR", directory)
    return directory


@pytest.fixture(autouse=True)
def no_admin_mail(monkeypatch):
    """No test sends a real email (kuantorflow#591).

    The app loads its own `.env` on import, so a developer whose checkout is
    configured to mail the admin would otherwise have the suite send one for
    every notice it exercises. With these unset the mailer is off and only
    logs; a test that wants it on sets them and stubs `smtplib`.
    """
    for name in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD",
                 "NOTIFY_EMAIL", "NOTIFY_DRY_RUN"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def chat_logs(tmp_path, monkeypatch, request):
    """Redirect Mykola's chat logs to a per-test temp directory.

    Same reason as settings_dir and action_logs: the chat endpoint appends a
    log file per exchange, and a restarted chat (ai_agent#54) opens one — all
    of which otherwise pile up in the real kuantorflow checkout's
    mykola_logs/. Tests that need a pre-existing conversation write it here.

    **Skipped for a `live` test**, which is the one kind that has no app in
    the process at all: it speaks HTTP to a deployed site and wants no
    fixture that imports one. Autouse is what made that impossible — a live
    test importing nothing but `requests` still failed in *setup* with
    `ModuleNotFoundError: No module named 'authlib'` on a machine that has
    the test runner and not the app's dependencies, which is exactly the
    machine a smoke check is run from.
    """
    if request.node.get_closest_marker("live"):
        return None
    import app as app_mod

    directory = tmp_path / "mykola_logs"
    directory.mkdir()
    monkeypatch.setattr("web.LOG_DIR", directory)
    return directory


@pytest.fixture()
def keyword():
    """Kept so tests naming it still resolve; the app reads no keyword since
    kuantorflow#199."""
    return TEST_KEYWORD


# The genuine implementations, captured before anything stubs them. A test
# that exercises `utils` itself -- rather than a route that happens to call it
# -- asks for `real_utils` and gets these back (kuantorflow#436).
def _capture_utils_originals():
    """Every public function `utils` exposes, before anything stubs it.

    Captured eagerly rather than as each name is first stubbed, so
    `real_utils` can restore *anything* -- a fixture that patches a utils
    function directly, without going through `_stub_everywhere`, would
    otherwise leave that name unrestorable (kuantorflow#436).
    """
    import utils
    return {name: getattr(utils, name) for name in dir(utils)
            if not name.startswith("__") and callable(getattr(utils, name))}


_UTILS_ORIGINALS = _capture_utils_originals()


def _remember(name):
    import utils
    if name not in _UTILS_ORIGINALS and hasattr(utils, name):
        _UTILS_ORIGINALS[name] = getattr(utils, name)


def _stub_everywhere(monkeypatch, app_mod, name, value, raising=False):
    """Stub a database reader on **`utils`, which owns it, and on `app`, which
    imported it** (kuantorflow#436).

    `app.py` opens with `from utils import get_topics, ...`, which copies each
    function into `app`'s namespace at import. There are then two names for one
    function, `app.py`'s own code reads its copy, and so the stubs here have
    always patched that copy. It works for exactly as long as every caller
    lives in `app.py`.

    #418 moves callers into feature modules, and a module that imports the same
    function gets a *third* copy. The patch on `app` reaches none of it, nothing
    raises, and the round quietly reads whatever `DB_*` points at while the
    suite stays green. Simulating one such move flagged 21 routes, all
    answering 200 -- see test_suite_stays_offline.py, which is what makes it
    visible at all.

    Patching the owner is the destination: `utils.get_topics` is looked up on
    every call, so one stub covers every module that will ever call it. Both
    are patched here because both spellings exist while the sweep is in
    progress -- app.py still binds these names today.

    `raising` is accepted and ignored: these stubs always create the name if it
    is absent, which is what every caller here meant by passing it.
    """
    _remember(name)
    monkeypatch.setattr("utils." + name, value, raising=False)
    monkeypatch.setattr(app_mod, name, value, raising=False)


UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class CsrfClient(FlaskClient):
    """A test client that sends the CSRF token, as the site's pages do (kuantorflow#647).

    Every request that changes data needs the session's token in an
    `X-CSRF-Token` header. Several hundred tests POST, and none of them is
    about the token, so the client supplies it: it puts a token in the session
    if there is none yet, the way a page render would, and sends it back.

    `csrf=False` sends nothing, for the tests that are about the check itself.
    """

    def open(self, *args, csrf=True, **kwargs):
        if csrf and str(kwargs.get("method", "GET")).upper() in UNSAFE_METHODS:
            with self.session_transaction() as session:
                token = session.setdefault("csrf_token", "test-csrf-token")
            headers = dict(kwargs.pop("headers", None) or {})
            headers.setdefault("X-CSRF-Token", token)
            kwargs["headers"] = headers
        return super().open(*args, **kwargs)


@pytest.fixture()
def app_module(monkeypatch):
    """The imported app module with a stubbed topic list, so that no test
    touches a real database by accident.

    It used to patch a known gate keyword in as well; since kuantorflow#199
    there is no `web.ACCESS_KEYWORD` to patch.
    """
    import app as app_mod

    # Every client the suite makes sends the CSRF token (kuantorflow#647),
    # including the few tests that call `app.test_client()` themselves.
    monkeypatch.setattr(app_mod.app, "test_client_class", CsrfClient)
    _stub_everywhere(monkeypatch, app_mod, "get_topics",
                     lambda owner_id=None, **kw: [])
    # The index page reads the grouped shape now (kuantorflow#218); /topics.json
    # reads both. Stubbed alongside get_topics so no test reaches a real
    # database by accident, which is the whole point of this fixture.
    _stub_everywhere(monkeypatch, app_mod, "get_topics_by_section",
                     lambda owner_id=None, alphabetical=False, **kw: [])
    # Any anonymous chat message counts itself against the daily ceiling
    # (kuantorflow#164) — a real database write. Stub it here so the whole
    # suite stays offline; the tests that care patch it themselves.
    _stub_everywhere(monkeypatch, app_mod, "claim_anonymous_message",
                        lambda limit: (True, 0), raising=False)
    # Default: no word already exists, so lookup tests reach the review popup
    # without touching a real DB (#145). Tests opt in by re-patching this.
    _stub_everywhere(monkeypatch, app_mod, "flashcard_word_exists", lambda word: False,
                        raising=False)
    # And the same for kuantorflow#377's chips, for the same reason: the
    # review popup asks the database what it already holds for every card it
    # is about to show, so *any* test that opens that popup would otherwise
    # open a connection to whatever DB_* points at. Nothing is saved by
    # default, so the popup renders unmarked; tests opt in by re-patching.
    _stub_everywhere(monkeypatch, app_mod, "find_saved_words",
                        lambda pairs: [{"exact": None, "others": []}
                                       for _ in pairs],
                        raising=False)
    # Real or fake asks which invented words a learner has already disputed
    # and won (kuantorflow#258), so *any* test that opens that round without
    # stubbing this reaches a real database -- found by the route walk in
    # test_suite_stays_offline.py, which is the first thing here that could
    # see it. Nothing confirmed by default; the tests that care re-patch it.
    monkeypatch.setattr("utils.confirmed_words", lambda: set(),
                        raising=False)
    # A skipped duplicate asks the database whether the stored card has gaps
    # this entry could fill (kuantorflow#349), so every duplicate answer runs
    # a query too - and since kuantorflow#377 reports what it filled, what a
    # developer happens to have in their local MySQL could decide an assertion
    # about the response. Nothing to fill by default; tests opt in.
    monkeypatch.setattr("utils.fill_missing_fields", lambda entry: [],
                        raising=False)
    # kuantorflow#382: the topic page resolves its name against the database
    # before it reads a card, so *every* test that opens one would otherwise
    # connect to whatever DB_* points at -- and get a 404, since the local deck
    # has none of the fixtures' topics. The default answer is the one the site
    # had before private topics existed: the topic is there, it is public, and
    # nobody in particular created it. Tests about visibility re-patch this.
    monkeypatch.setattr("utils.resolve_topic",
        lambda name=None, viewer_id=None, admin=False, topic_id=None: (
            {"id": 1, "name": name, "is_public": True,
             "created_by_user_id": None, "creator": None} if name else None),
        raising=False)
    monkeypatch.setattr("utils.private_topics",
                        lambda viewer_id=None, admin=False: {}, raising=False)
    # kuantorflow#388: every word lookup now claims a slot against a daily
    # counter *before* the providers run, so any test that posts `parse_word`
    # or calls /lookup.json would otherwise write to whatever DB_* points at.
    # The default is "allowed, nothing counted"; the tests about the cap patch
    # this themselves. The session nudge needs no stub -- it is a cookie.
    monkeypatch.setattr("utils.claim_word_lookup",
                        lambda user_id, user_limit, anon_limit, **kw: (True, None, 0),
                        raising=False)
    # kuantorflow#237's counter needs the same treatment, and #406 is what
    # found that it never got it: `_generation_refusal()` claims a slot in
    # `text_generation_usage` before the model call, so every test that posts a
    # generated text or a topic idea was writing to whatever DB_* points at --
    # and once the real row reached GENERATION_USER_DAILY those tests started
    # failing for a reason that had nothing to do with them. A suite that
    # passes ten times a day and then stops is worse than one that never
    # passed.
    monkeypatch.setattr("utils.claim_text_generation",
                        lambda user_id, user_limit, daily_limit, **kw: (True, None, 0),
                        raising=False)
    # #406's batch claim, for the same reason and with the same default.
    monkeypatch.setattr("utils.claim_word_lookups",
                        lambda user_id, count, user_limit, anon_limit, **kw:
                        (True, None, 0), raising=False)
    monkeypatch.setattr("utils.lookups_used_today",
                        lambda user_id: 0, raising=False)
    # kuantorflow#447: the per-account ceilings on chat, recap and notes
    # upload claim through one function, so one stub covers all three -- and
    # will cover the next one without an edit here, which is the point of the
    # shared primitive. "Allowed, nothing counted"; the tests about the
    # ceilings patch this themselves.
    #
    # Without it the fake cursor's rowcount of 0 reads as "the row did not
    # advance", so every guarded action is refused and eighteen tests fail on
    # a ceiling none of them is about.
    monkeypatch.setattr("utils.claim_action",
                        lambda action, user_id, limit, amount=1: (True, 0),
                        raising=False)
    monkeypatch.setattr("utils.action_used_today",
                        lambda action, user_id: 0, raising=False)
    monkeypatch.setattr("utils.existing_words",
                        lambda owner_id=None: set(), raising=False)
    # kuantorflow#338: every graded round a *signed-in* learner finishes
    # appends to `recall_answers`, so every `user_client` test that posts a
    # round would otherwise INSERT into whatever DB_* points at -- and local
    # MySQL is reachable, so it would succeed, quietly. Nothing written by
    # default; test_recall_answers.py records the calls.
    monkeypatch.setattr("utils.record_answers",
                        lambda user_id, game, answers: 0, raising=False)
    # kuantorflow#479: and after the log, the schedule is refreshed from it --
    # a read and an upsert against the same database, for the same rounds.
    monkeypatch.setattr("utils.refresh_schedule",
                        lambda user_id, words: 0, raising=False)
    # kuantorflow#480: every round a signed-in learner is *dealt* reads their
    # schedule to weight the draw. No schedule by default, which is the
    # uniform draw every test was written against.
    monkeypatch.setattr("utils.due_dates", lambda user_id: {}, raising=False)
    # kuantorflow#598: the browser's check-in writes a `visits` row; nothing
    # recorded by default, test_visits.py records the calls.
    monkeypatch.setattr("utils.record_visit", lambda *a, **k: None, raising=False)
    # kuantorflow#100: the aspect-pairs table and the Wiktionary lookup that
    # fills it. Nothing stored and nothing asked by default; test_aspect_pairs
    # sets its own.
    monkeypatch.setattr("utils.aspect_partners", lambda lang, forms: {}, raising=False)
    monkeypatch.setattr("utils.aspect_forms_checked", lambda lang, forms: set(), raising=False)
    monkeypatch.setattr("utils.save_aspect_pairs", lambda lang, found: 0, raising=False)
    monkeypatch.setattr("aspects.fetch_partners", lambda forms, lang, **kw: {}, raising=False)
    # kuantorflow#612: stored verdicts for quiz answers; nothing stored by default.
    monkeypatch.setattr("utils.answer_verdicts", lambda lang, keys: {}, raising=False)
    monkeypatch.setattr("utils.save_answer_verdicts", lambda lang, rows: 0, raising=False)
    # kuantorflow#529: a review, and the front page's badge, read the words
    # answered today to put them back to their start-of-day dates. Nothing
    # answered today by default -- the review as it was before #529.
    monkeypatch.setattr("utils.histories_answered_since",
                        lambda user_id, since: {}, raising=False)
    # kuantorflow#493: *My progress* reads the learner's whole schedule and log.
    # Nothing recorded by default; the tests that care install rows.
    monkeypatch.setattr("utils.schedule_rows", lambda user_id: [], raising=False)
    monkeypatch.setattr("utils.answer_rows", lambda user_id: [], raising=False)
    return app_mod


class FakeCardCursor:
    """A cursor that answers the statements the card write paths run.

    `save_flashcard()` and `move_flashcard()` stopped being one query each when
    topics became a table (kuantorflow#207): a topic **name** now has to be
    resolved to an id, which adds a lookup and sometimes an insert. A fake that
    handed back the same canned row to every `fetchone()` cannot represent that
    — it would answer the topic lookup with a flashcards row — so this one
    dispatches on the statement it was last given.

    Each canned row says what the database *contains*, not what should happen:

    - `card` — the row behind ``SELECT ... FROM flashcards WHERE id``, as
      ``(word, topic, topic_id, added_by_user_id[, kind])``. None means no
      such card. A four-item row is a word card, as the column's default makes
      every card the database held before kuantorflow#656.
    - `duplicate` — the answer to the word+pos check; None means "not a
      duplicate", which is what lets a save proceed.
    - `topic` — the row behind ``SELECT id, name FROM topics WHERE name``, as
      ``(id, name)``. **None means the topic does not exist yet**, so the code
      under test creates it — the case worth exercising most.
    - `update_rows` — what the conditional UPDATE reports. 0 is a refusal, and
      is how "the card changed hands between the read and the write" is staged.
    """

    def __init__(self, *, card=None, duplicate=None, topic=None,
                 update_rows=1, topic_id=3, card_id=42, section_id=6):
        self.card = card
        self.duplicate = duplicate
        self.topic = topic
        self.update_rows = update_rows
        self.topic_id = topic_id
        self.card_id = card_id
        # The id of 'Other', the section a new topic is filed under
        # (kuantorflow#215). `None` models a database whose section rows have
        # not been inserted yet, where a topic is created without one.
        self.section_id = section_id
        self.queries = []
        self.rowcount = 1
        self.lastrowid = card_id
        self._last = ""

    def execute(self, query, params=None):
        collapsed = " ".join(query.split())
        self.queries.append((collapsed, params))
        self._last = collapsed
        if collapsed.startswith("INSERT INTO topics"):
            # A row that was not there: MySQL reports one affected row and
            # LAST_INSERT_ID() gives the new id. Both are what tell
            # _get_or_create_topic() that *it* created the topic.
            self.rowcount = 1
            self.lastrowid = self.topic_id
        elif collapsed.startswith("INSERT INTO flashcards"):
            self.lastrowid = self.card_id
        elif collapsed.startswith("UPDATE flashcards"):
            self.rowcount = self.update_rows

    def fetchone(self):
        if "FROM topics WHERE name" in self._last:
            return self.topic
        if "FROM topics WHERE id" in self._last:
            return (self.topic[1],) if self.topic else None
        # Answered explicitly rather than falling through to `duplicate`
        # (kuantorflow#215): the section lookup happens on the same cursor, and
        # a test that sets `duplicate` would otherwise hand its value back here
        # as a section id.
        if "FROM topic_sections WHERE name" in self._last:
            return (self.section_id,) if self.section_id is not None else None
        # The card's own row. Since kuantorflow#210 the move reads it joined to
        # topics, for the topic's name (`... WHERE f.id = %s`).
        if "FROM flashcards WHERE id" in self._last or "WHERE f.id =" in self._last:
            if self.card is not None and len(self.card) == 4:
                return tuple(self.card) + ("word",)
            return self.card
        return self.duplicate       # the word+pos duplicate check

    def fetchall(self):
        return []

    def close(self):
        pass


class FakeCardConn:
    """The connection around a FakeCardCursor; records whether it committed."""

    def __init__(self, cursor):
        self._cursor = cursor
        self.committed = False

    def cursor(self, **kwargs):
        return self._cursor

    def commit(self):
        self.committed = True

    def close(self):
        pass


def fake_card_db(monkeypatch, **kwargs):
    """Point utils at a FakeCardCursor. Returns (cursor, connection)."""
    import utils

    cursor = FakeCardCursor(**kwargs)
    conn = FakeCardConn(cursor)
    monkeypatch.setattr(utils, "get_db_connection", lambda: conn)
    return cursor, conn


def inserted_card(cursor):
    """The ``INSERT INTO flashcards`` statement and its parameters.

    Not simply "the first INSERT": creating a topic inserts too, and it happens
    first (kuantorflow#207).
    """
    return next((q, p) for q, p in cursor.queries
                if q.startswith("INSERT INTO flashcards"))


class SavedCards(list):
    """Cards captured from save_flashcard(), and who each was attributed to.

    Still a plain list of entries, so `saved[0]["word"]` keeps working; the
    owner ids (kuantorflow#89) ride alongside in `owner_ids`, index for index,
    and since kuantorflow#379 so does `allowed_duplicates` -- whether that
    call was told it may write past #101.
    """

    def __init__(self):
        super().__init__()
        self.owner_ids = []
        self.allowed_duplicates = []


@pytest.fixture()
def saved(app_module, monkeypatch):
    """Capture save_flashcard() calls instead of writing to MySQL."""
    captured = SavedCards()

    def fake_save(entry, added_by_user_id=None, allow_duplicate=False):
        captured.append(entry)
        captured.owner_ids.append(added_by_user_id)
        captured.allowed_duplicates.append(allow_duplicate)
        return 1

    monkeypatch.setattr("utils.save_flashcard", fake_save)
    return captured


@pytest.fixture(autouse=True)
def block_state(request, monkeypatch):
    """No account is blocked unless a test says so (kuantorflow#126).

    Autouse because `app.current_block()` runs on every signed-in request —
    the widget, the card pages and every save route ask it. Without this the
    offline suite would open a real connection to whatever `DB_*` points at:
    the same trap the `saved` fixture exists for, since local MySQL *is*
    reachable and "offline" is a property of the fixtures, not the network.

    A test that wants a blocked account calls `block_state.block(...)`.

    **Skipped for a `live` test**, for the reason written on `chat_logs`: it
    took `app_module` as a parameter, so every test in the suite imported the
    app during setup whether or not it had any use for one.
    """
    if request.node.get_closest_marker("live"):
        return None
    app_module = request.getfixturevalue("app_module")

    class BlockState:
        def __init__(self):
            self.value = None

        def block(self, reason="spam in chat", at="2026-08-02 10:00:00"):
            """Block whoever the request is signed in as."""
            self.value = (at, reason)
            return self.value

    state = BlockState()
    # Keyed on there being a user id at all: an anonymous visitor has no
    # account to block, exactly as get_user_block() answers None for one.
    _stub_everywhere(monkeypatch, app_module, "get_user_block",
                     lambda user_id: state.value if user_id else None)
    return state


@pytest.fixture()
def real_utils(app_module, monkeypatch):
    """The genuine `utils` functions, for a test that exercises `utils` itself.

    The stubs exist to stop a *route* reaching a database. A unit test of
    `utils` installs its own fake cursor and then calls the real function, so
    for those the stub is not protection but interference -- it answers before
    the code under test runs. Depends on `app_module` so it is applied after
    the stubbing, not before.
    """
    import utils
    for name, original in _UTILS_ORIGINALS.items():
        monkeypatch.setattr(utils, name, original)
    return utils


@pytest.fixture()
def client(app_module):
    """A plain, anonymous test client.

    It used to POST the keyword to `/enter` first; since kuantorflow#199 there
    is no gate, so there is nothing to enter and this is the same object
    `fresh_client` returns.

    **Both fixtures are kept rather than collapsed into one.** Several hundred
    tests name one or the other, and the distinction they encoded — *inside
    the gate* versus *outside it* — has been removed rather than inverted, so
    renaming them would be a large diff that says nothing. Where the
    difference still matters a test says so in its own words: `fresh_client`
    now means only "a client with no session", which is what several tests
    about sign-in and cookies actually want.
    """
    return app_module.app.test_client()


@pytest.fixture()
def fresh_client(app_module):
    """A test client with no session. Identical to `client` since #199."""
    return app_module.app.test_client()


TEST_USER_EMAIL = "test.user@gmail.com"
TEST_USER_ID = 7


@pytest.fixture()
def user_client(client):
    """A test client through the gate AND signed in (session identity only).

    Changing settings requires a signed-in user since kuantorflow#102 —
    anonymous visitors share config-default.json, which is read-only for
    them. Settings saved through this client land in
    config-test.user.json.

    The session carries an `id` as a real one does since kuantorflow#148 —
    that is the id cards are attributed to (#89)."""
    with client.session_transaction() as sess:
        sess["user"] = {"id": TEST_USER_ID, "name": "Test User",
                        "email": TEST_USER_EMAIL}
    return client


# --- a stylesheet's cascade, resolved (kuantorflow#576, #578) ----------------
# The suite cannot lay a page out, so a layout bug that is really a cascade bug
# (a later rule of equal specificity winning) is checked by resolving the
# cascade for one element the way a browser would: matching selectors, then
# specificity, then source order, with the phone media query applied or not.
# Class and id selectors; an element is its chain of sets from an ancestor
# down, an id written `#id` among the classes. Only what those tests need: plain rules and one level of @media.

PHONE_QUERY = "(max-width: 640px)"
# Media that hold on every screen. Anything else but the phone query is
# skipped, which is right for print and wider breakpoints and is why these two
# are named: a rule under `@media all` must not vanish from the resolution.
ALWAYS_MEDIA = {None, "all", "screen"}


def css_rules(css):
    """`(media, selector, declarations)` in source order; media is None at top
    level."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out, i = [], 0
    while True:
        brace = css.find("{", i)
        if brace < 0:
            return out
        head = css[i:brace].strip()
        if head.startswith("@media"):
            depth, j = 1, brace + 1
            while depth:
                depth += {"{": 1, "}": -1}.get(css[j], 0)
                j += 1
            media = " ".join(head[len("@media"):].split())
            out += [(media, s, d) for _, s, d in css_rules(css[brace + 1:j - 1])]
            i = j
        else:
            end = css.index("}", brace)
            out.append((None, head, css[brace + 1:end]))
            i = end + 1


def _css_tokens(compound):
    """`.a.b#c` -> {"a", "b", "#c"}: a class by its name, an id with its `#`."""
    return {t[1:] if t[0] == "." else t for t in re.findall(r"[.#][\w-]+", compound)}


def _css_matches(selector, chain):
    """A descendant selector of class and id compounds against a chain of
    sets, where an element's id is written `#id` among its classes (#580)."""
    parts = selector.split()
    if not all(re.fullmatch(r"([.#][\w-]+)+", p) for p in parts):
        return False
    compounds = [_css_tokens(p) for p in parts]
    if not compounds[-1] <= chain[-1]:
        return False
    ancestors = iter(chain[:-1])
    return all(any(c <= a for a in ancestors) for c in compounds[:-1])


def css_winning(css, chain, prop, phone):
    """The value of `prop` that wins on the element, or None."""
    best = None
    for order, (media, selectors, decls) in enumerate(css_rules(css)):
        if media not in ALWAYS_MEDIA and not (phone and media == PHONE_QUERY):
            continue
        values = dict((k.strip(), v.strip()) for k, v in
                      (d.split(":", 1) for d in decls.split(";") if ":" in d))
        if prop not in values:
            continue
        for selector in (s.strip() for s in selectors.split(",")):
            if _css_matches(selector, chain):
                rank = (selector.count("#"), selector.count("."), order)
                if best is None or rank > best[0]:
                    best = (rank, values[prop])
    return best and best[1]
