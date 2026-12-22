"""Interview questions against a real MySQL (kuantorflow#656).

The offline fakes return whatever a test hands them, so they cannot show that
the `kind` column exists after `apply_schema.py`, that the deck query filters
on it, that the import's dedupe is per owner, or that the privacy guards hold.
These are the SQL halves of test_interview_deck.py.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from dotenv import load_dotenv


@pytest.fixture(autouse=True)
def _the_real_utils(real_utils):
    """A real scratch database, so the offline stubs would answer first
    (kuantorflow#436)."""


AUTO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(AUTO_ROOT / ".env")

KUANTORFLOW_PATH = Path(os.environ.get(
    "KUANTORFLOW_PATH", str(AUTO_ROOT.parent.parent / "kuantorflow")))
SCRIPT = KUANTORFLOW_PATH / "scripts" / "apply_schema.py"

SCRATCH_DB = "kuantorflow_interview_deck_test"

pytestmark = pytest.mark.db


def _prerequisites_met():
    return (
        os.environ.get("RUN_DB_ROUNDTRIP") == "1"
        and os.environ.get("DB_HOST") in ("localhost", "127.0.0.1")
        and os.environ.get("DB_PASSWORD")
        and SCRIPT.exists()
    )


requires_local_db = pytest.mark.skipif(
    not _prerequisites_met(),
    reason="opt-in: set RUN_DB_ROUNDTRIP=1 with a local MySQL (DB_HOST=localhost) "
    "and DB_* configured; the test creates its own scratch database",
)


def _connect(database=None):
    import mysql.connector
    return mysql.connector.connect(
        user=os.environ.get("DB_USER", "kuantorflow"),
        password=os.environ["DB_PASSWORD"],
        host=os.environ["DB_HOST"],
        database=database,
    )


def _execute(statements, database=None):
    conn = _connect(database)
    try:
        cursor = conn.cursor()
        for statement in statements:
            cursor.execute(statement)
        conn.commit()
        cursor.close()
    finally:
        conn.close()


def _query(sql, params=()):
    conn = _connect(SCRATCH_DB)
    try:
        cursor = conn.cursor()
        cursor.execute(sql, params)
        found = cursor.fetchall()
        cursor.close()
    finally:
        conn.close()
    return found


@pytest.fixture()
def scratch_db(monkeypatch):
    _execute([f"DROP DATABASE IF EXISTS {SCRATCH_DB}",
              f"CREATE DATABASE {SCRATCH_DB} CHARACTER SET utf8mb4"])
    subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True,
                   env=dict(os.environ, DB_NAME=SCRATCH_DB),
                   cwd=str(KUANTORFLOW_PATH), check=True)
    monkeypatch.setenv("DB_NAME", SCRATCH_DB)
    try:
        yield SCRATCH_DB
    finally:
        _execute([f"DROP DATABASE IF EXISTS {SCRATCH_DB}"])



@pytest.fixture()
def people(scratch_db):
    import utils
    me, _, _ = utils.upsert_user("sub-656-me", "me@example.com")
    other, _, _ = utils.upsert_user("sub-656-other", "other@example.com")
    return me, other


QUESTION = {"word": "Why does set(products) fail?", "explanation_en": "Define __hash__."}


def _question(owner, topic="Interview questions", text=None):
    import utils
    utils.ensure_private_topic(topic, owner)
    entry = dict(QUESTION, topic=topic)
    if text:
        entry["word"] = text
    return utils.save_flashcard(entry, owner, kind=utils.CARD_QUESTION)


@requires_local_db
def test_the_schema_gives_every_card_a_kind_that_defaults_to_word(people):
    import utils
    utils.save_flashcard({"word": "acquit", "pos": "verb", "topic": "Law"})
    assert _query("SELECT word, kind FROM flashcards") == [("acquit", "word")]


@requires_local_db
def test_an_old_database_gains_the_column_with_every_card_a_word(scratch_db):
    """The migration step: drop the column, re-run the script, and the cards
    already there come back as words."""
    import utils
    utils.save_flashcard({"word": "acquit", "pos": "verb", "topic": "Law"})
    _execute(["ALTER TABLE flashcards DROP COLUMN kind"], SCRATCH_DB)
    subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True,
                   env=dict(os.environ, DB_NAME=SCRATCH_DB),
                   cwd=str(KUANTORFLOW_PATH), check=True)
    assert _query("SELECT word, kind FROM flashcards") == [("acquit", "word")]


@requires_local_db
def test_the_deck_query_returns_words_unless_asked(people):
    import utils
    me, _ = people
    utils.save_flashcard({"word": "acquit", "pos": "verb",
                          "topic": "Interview questions"}, me)
    _question(me)
    words = utils.get_flashcards_by_topics(["Interview questions"], viewer_id=me)
    every = utils.get_flashcards_by_topics(["Interview questions"], viewer_id=me,
                                           kinds=None)
    assert [c["word"] for c in words] == ["acquit"]
    assert sorted(c["kind"] for c in every) == ["question", "word"]


@requires_local_db
def test_the_import_dedupe_is_per_owner(people):
    """Twice for one learner adds one card; another learner's same question
    is theirs; and a question never blocks a word, or a word a question."""
    import utils
    me, other = people
    assert _question(me) is not None
    assert _question(me) is None
    assert _question(other, topic="Their questions") is not None
    assert utils.save_flashcard({"word": QUESTION["word"], "topic": "Law"}) is not None
    assert _query("SELECT COUNT(*) FROM flashcards WHERE kind = 'question'") == [(2,)]


@requires_local_db
def test_the_import_files_into_a_private_topic(people):
    import utils
    me, _ = people
    _question(me)
    assert _query("SELECT is_public, namespace FROM topics "
                  "WHERE name = 'Interview questions'") == [(0, me)]


@requires_local_db
def test_the_import_refuses_a_public_topic(people):
    import utils
    me, _ = people
    utils.save_flashcard({"word": "acquit", "pos": "verb", "topic": "Law"})
    assert utils.ensure_private_topic("Law", me) == (None, "public")


@requires_local_db
def test_another_learner_sees_none_of_it(people):
    import utils
    me, other = people
    card_id = _question(me)
    assert utils.question_cards(other) == []
    assert [c["id"] for c in utils.question_cards(me)] == [card_id]
    assert utils.get_flashcards_by_topics(["Interview questions"], viewer_id=other,
                                          kinds=None) == []
    assert utils.move_flashcard(card_id, "Mine now", owner_id=other)[0] == "denied"
    assert utils.update_flashcard(card_id, {"explanation_en": "x"},
                                  owner_id=other)[0] == "denied"
    assert utils.delete_flashcard(card_id, owner_id=other)[1] == "denied"
    assert len(utils.question_cards(me)) == 1


@requires_local_db
def test_a_question_moves_only_into_its_owners_private_topics(people):
    import utils
    me, _ = people
    card_id = _question(me)
    utils.save_flashcard({"word": "acquit", "pos": "verb", "topic": "Law"})
    assert utils.move_flashcard(card_id, "Law", owner_id=me)[0] == "private_only"
    assert utils.move_flashcard(card_id, "Brand new", owner_id=me)[0] == "private_only"
    utils.ensure_private_topic("Interview: Sigma", me)
    assert utils.move_flashcard(card_id, "Interview: Sigma", owner_id=me)[0] == "moved"


@requires_local_db
def test_a_topic_holding_questions_cannot_be_made_public(people):
    import utils
    me, _ = people
    _question(me)
    topic_id = _query("SELECT id FROM topics WHERE name = 'Interview questions'")[0][0]
    assert utils.set_topic_visibility(topic_id, True, viewer_id=me) == "questions"
    assert _query("SELECT is_public FROM topics WHERE id = %s", (topic_id,)) == [(0,)]


@requires_local_db
def test_a_mark_and_the_rebuild_agree(people):
    """The ticket: rebuild_schedule gives the same result as the live update."""
    import utils
    me, _ = people
    card_id = _question(me)
    card = {"id": card_id, "word": QUESTION["word"], "pos": None}
    utils.record_answers(me, "interview", [(card, True)])
    utils.refresh_schedule(me, [(card["word"], None)])
    live = _query("SELECT word, pos, reps, interval_days, due_on FROM recall_schedule")
    _execute(["DELETE FROM recall_schedule"], SCRATCH_DB)
    utils.rebuild_schedules()
    assert _query("SELECT word, pos, reps, interval_days, due_on "
                  "FROM recall_schedule") == live
    assert live and live[0][2] == 1
