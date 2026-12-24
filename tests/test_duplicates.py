"""Duplicate prevention on repeated lookups (kuantorflow#101).

save_flashcard() must skip a card whose word + part of speech already exists,
and every save path must tell the user: /cards/add reports {duplicate: true}
(the popup marks the card 'Already in DB' before it is pressed, #377), the
automatic-add flow counts skips in its
banner. The utils-level tests drive save_flashcard against a fake DB
connection; the route-level tests stub save_flashcard as usual.
"""

import utils
from conftest import fake_card_db
from maintenance.dedup_flashcards import find_duplicates


# --- save_flashcard against a fake connection ---------------------------------

class FakeCursor:
    def __init__(self, existing_row=None, rows=()):
        self.existing = existing_row
        self.rows = list(rows)
        self.queries = []
        self.lastrowid = 42

    def execute(self, query, params=None):
        self.queries.append((" ".join(query.split()), params))

    def fetchone(self):
        return self.existing

    def fetchall(self):
        return self.rows

    def close(self):
        pass


class FakeConn:
    def __init__(self, cursor):
        self._cursor = cursor
        self.committed = False

    def cursor(self, **kwargs):
        return self._cursor

    def commit(self):
        self.committed = True

    def close(self):
        pass


ENTRY = {"word": "resilient", "pos": "adjective", "topic": "vocab"}


def _fake_db(monkeypatch, cursor):
    conn = FakeConn(cursor)
    monkeypatch.setattr(utils, "get_db_connection", lambda: conn)
    return conn


def test_duplicate_word_pos_is_skipped(monkeypatch):
    cursor, conn = fake_card_db(monkeypatch, duplicate=(7,))  # word+pos exists
    assert utils.save_flashcard(dict(ENTRY)) is None
    assert not any("INSERT" in q for q, _ in cursor.queries), \
        "a duplicate must not be inserted"
    assert conn.committed is False


def test_a_duplicate_leaves_no_topic_behind(monkeypatch):
    """The topic is resolved *after* the duplicate check (kuantorflow#207).

    Naming a topic that does not exist yet on a card that is about to be
    refused must not create it — the save is the only reason the topic was
    being asked for.
    """
    cursor, _ = fake_card_db(monkeypatch, duplicate=(7,), topic=None)
    assert utils.save_flashcard(dict(ENTRY, topic="a topic never seen")) is None
    assert not any("topics" in q for q, _ in cursor.queries), \
        "a refused save must not so much as look the topic up"


def test_new_card_is_inserted(monkeypatch):
    cursor, conn = fake_card_db(monkeypatch, duplicate=None)
    assert utils.save_flashcard(dict(ENTRY)) == 42
    assert any(q.startswith("INSERT INTO flashcards") for q, _ in cursor.queries)
    assert conn.committed is True


def test_the_duplicate_check_runs_before_anything_else(monkeypatch):
    """Its position is the whole reason the test above holds."""
    cursor, _ = fake_card_db(monkeypatch, duplicate=None)
    utils.save_flashcard(dict(ENTRY))
    assert "pos <=> %s" in cursor.queries[0][0]


def test_duplicate_check_is_null_safe_on_pos(monkeypatch):
    """pos-less cards (.mht imports) must deduplicate too: the check uses the
    NULL-safe <=> comparison with the entry's (possibly None) pos."""
    cursor, _ = fake_card_db(monkeypatch, duplicate=None)
    utils.save_flashcard({"word": "ubiquitous", "topic": "vocab"})
    check_query, params = cursor.queries[0]
    assert "pos <=> %s" in check_query
    # and only against words: a question never blocks one (kuantorflow#656)
    assert params == ("ubiquitous", None, utils.CARD_WORD)


# --- flashcard_word_exists (the early-warning check, #145) ---------------------

def test_flashcard_word_exists_true(monkeypatch, real_utils):
    cursor = FakeCursor(existing_row=(1,))
    _fake_db(monkeypatch, cursor)
    assert utils.flashcard_word_exists("run") is True
    query, params = cursor.queries[0]
    assert "SELECT 1 FROM flashcards WHERE word = %s" in query
    assert params == ("run",)


def test_flashcard_word_exists_false(monkeypatch):
    _fake_db(monkeypatch, FakeCursor(existing_row=None))
    assert utils.flashcard_word_exists("nope") is False


# --- the save routes report duplicates ----------------------------------------

def test_add_card_reports_duplicate(user_client, app_module, monkeypatch):
    monkeypatch.setattr("utils.save_flashcard",
                        lambda entry, added_by_user_id=None, **kw: None)
    r = user_client.post("/cards/add", data={"word": "resilient", "pos": "adjective"})
    assert r.status_code == 200
    assert r.get_json() == {"ok": True, "saved": False, "duplicate": True}


def test_review_popup_knows_the_duplicate_state(client, app_module, monkeypatch, saved):
    """The popup says a word is already saved.

    Since kuantorflow#377 it says so on the card, before anything is pressed,
    rather than on the button afterwards -- and the button's caption became
    "Added" once the press was confirmed, since the word is in the deck either
    way and what did not happen is the tooltip's job.

    So this stubs the deck and asserts the chip. It used to pass on the
    caption alone, which meant it would have gone on passing on those words
    being somewhere in the page long after the script stopped using them.
    """
    monkeypatch.setattr("utils.find_saved_words",
        lambda pairs: [{"exact": (1, 7), "others": []} for _ in pairs],
        raising=False)
    monkeypatch.setattr("parsers.lookup_word",
        lambda word, topic=None, **providers: [
            {"word": word, "pos": "noun", "topic": topic}],
    )
    body = client.post("/", data={"action": "parse_word", "word": "run"}).get_data(as_text=True)
    assert 'data-already="card"' in body
    assert "Already in DB" in body


def _stub_lookup_two_cards(app_module, monkeypatch):
    monkeypatch.setattr("parsers.lookup_word",
        lambda word, topic=None, **providers: [
            {"word": word, "pos": "adjective", "topic": topic},
            {"word": word, "pos": "noun", "topic": topic},
        ],
    )


def test_auto_add_banner_counts_skipped_duplicates(user_client, app_module, monkeypatch):
    _stub_lookup_two_cards(app_module, monkeypatch)
    # the noun card is already in the DB, the adjective card is new
    monkeypatch.setattr("utils.save_flashcard",
        lambda entry, added_by_user_id=None, **kw: None if entry["pos"] == "noun" else 1,
    )
    user_client.post("/settings", json={"cards_automatically": True})
    body = user_client.post("/", data={"action": "parse_word", "word": "resilient"},
                       follow_redirects=True).get_data(as_text=True)
    assert ("Added 1 card(s) for &#39;resilient&#39; automatically, "
            "skipped 1 already in the database.") in body


def test_auto_add_banner_when_everything_is_a_duplicate(user_client, app_module, monkeypatch):
    _stub_lookup_two_cards(app_module, monkeypatch)
    monkeypatch.setattr("utils.save_flashcard",
                        lambda entry, added_by_user_id=None, **kw: None)
    user_client.post("/settings", json={"cards_automatically": True})
    body = user_client.post("/", data={"action": "parse_word", "word": "resilient"},
                       follow_redirects=True).get_data(as_text=True)
    assert "All 2 card(s) for &#39;resilient&#39; are already in the database" in body
    assert "nothing added" in body


# --- the dedup maintenance script ---------------------------------------------

def test_find_duplicates_groups_and_keeps_oldest():
    rows = [
        (1, "run", "verb", "general"),
        (2, "Run", "verb", "sports"),      # duplicate of 1 (case-insensitive)
        (3, "run", "noun", "general"),     # different pos — not a duplicate
        (4, "ubiquitous", None, "vocab"),
        (5, "ubiquitous", None, "vocab"),  # NULL pos duplicates group too
        (6, "unique", "adjective", "vocab"),
    ]
    cursor = FakeCursor(rows=rows)
    groups = find_duplicates(cursor)
    assert [(kept[0], [d[0] for d in dupes]) for kept, dupes in groups] == [
        (1, [2]),
        (4, [5]),
    ]
