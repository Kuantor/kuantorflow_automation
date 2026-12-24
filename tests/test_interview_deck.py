"""Interview questions: question cards on the words' schedule (kuantorflow#656).

A question card is a `flashcards` row with `kind='question'`: the question in
`word`, the learner's best answer in `explanation_en`, in a private topic. The
interview review (`/interview`) deals the learner's own questions, due first,
and a self-marked answer goes into the same answer log as a game's. What is
pinned here, with the offline fakes:

* **the schedule** -- an interview answer is self-marked, so it replays exactly
  as *Fill the gap*'s tick does (#484), and a second mark the same day moves
  nothing;
* **the games** -- no game, no review and no word list ever shows a question;
* **the review** -- who may use it, the order it deals in, what a mark writes;
* **the import** -- the parser, both layouts, and its refusals.

The SQL halves -- the `kind` filter, the per-owner dedupe that makes the import
idempotent, the privacy guards -- are in test_interview_deck_db.py, against a
real MySQL, because the fakes would agree with any clause.
"""

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

import games
import recall
from conftest import TEST_USER_ID

TODAY = date(2026, 12, 22)

QUESTION_TEXT = "Product has __eq__ by sku and set(products) fails. Why?"
QUESTIONS = [
    {"id": 901, "word": "Tell me about yourself in two minutes.", "pos": None,
     "explanation_en": "MSc, React, two concrete offers.", "topic": "Interview questions",
     "kind": "question"},
    {"id": 902, "word": QUESTION_TEXT, "pos": None,
     "explanation_en": "TypeError: unhashable type. Define __hash__ on sku.",
     "topic": "Interview questions", "kind": "question"},
    {"id": 903, "word": "Who checks the tests Claude Code writes?", "pos": None,
     "explanation_en": "I do: read the assertions, break the line, watch it fail.",
     "topic": "Interview questions", "kind": "question"},
    {"id": 904, "word": "What does liveness check in Kubernetes?", "pos": None,
     "explanation_en": "Whether to restart the container.",
     "topic": "Interview questions", "kind": "question"},
]
# 902 is three days overdue, 901 is due today, 903 was never answered and 904
# comes back next week. The queue is 902, 901, then 903.
SCHEDULE = {
    QUESTIONS[0]["word"]: TODAY,
    QUESTIONS[1]["word"]: TODAY - timedelta(days=3),
    QUESTIONS[3]["word"]: TODAY + timedelta(days=7),
}


def _at(day, hour=12):
    return datetime(day.year, day.month, day.day, hour)


# --- the schedule ------------------------------------------------------------------

def test_an_interview_answer_is_self_marked_and_interview_is_no_game():
    """Declared once, on an Activity, as every self-marked game is -- and kept
    out of ACTIVITIES, which every game surface renders from."""
    assert games.INTERVIEW.self_marked
    assert games.INTERVIEW.slug in recall.SELF_MARKED_GAMES
    assert games.INTERVIEW.slug not in games.ACTIVITIES


def test_a_questions_marks_replay_to_the_schedule_a_words_ticks_would():
    """The ticket's first test: no rule of its own for questions."""
    # Passes on the days they fall due: a checked game would grow the third
    # interval past six days, where #484 caps a tick.
    days = [TODAY, TODAY + timedelta(days=1), TODAY + timedelta(days=7),
            TODAY + timedelta(days=13)]
    marks = [True, True, True, True]

    def answers(game):
        return [recall.answer_from_row(_at(day), correct, game)
                for day, correct in zip(days, marks)]

    interview = recall.replay(answers("interview"))
    assert interview == recall.replay(answers("fill_the_gap"))
    # and differs from a checked game's, so the comparison is not vacuous
    assert interview != recall.replay(answers("spell_it"))


def test_a_second_mark_the_same_day_does_not_move_the_schedule():
    first = recall.answer_from_row(_at(TODAY, 9), True, "interview")
    second = recall.answer_from_row(_at(TODAY, 18), False, "interview")
    assert recall.replay([first, second]) == recall.replay([first])


# --- the games never see a question ------------------------------------------------

@pytest.fixture()
def question_deck(app_module, monkeypatch):
    """A deck whose only cards are questions, served the way the real query
    serves them: words unless `kinds` asks for more."""
    import utils

    def by_topics(topics, owner_id=None, viewer_id=None, admin=False,
                  kinds=("word",)):
        return [dict(card) for card in QUESTIONS
                if not kinds or card["kind"] in kinds]

    def by_topic(topic, owner_id=None, viewer_id=None, admin=False,
                 kinds=("word",)):
        return by_topics([topic], owner_id, viewer_id, admin, kinds)

    for module in ("utils", "rounds", "cards", "chat", "app"):
        mod = sys.modules.get(module)
        if mod is not None and hasattr(mod, "get_flashcards_by_topics"):
            monkeypatch.setattr(mod, "get_flashcards_by_topics", by_topics)
        if mod is not None and hasattr(mod, "get_flashcards_by_topic"):
            monkeypatch.setattr(mod, "get_flashcards_by_topic", by_topic)
    monkeypatch.setattr(utils, "get_topics_by_section",
                        lambda *a, **kw: [("Other", [("Interview questions", 4)])])
    return QUESTIONS


def test_the_deck_query_returns_words_unless_asked():
    """The default is the guard: a caller that does not know about questions
    gets none. test_interview_deck_db proves the SQL honours it."""
    import inspect
    import utils

    for name in ("get_flashcards_by_topics", "get_flashcards_by_topic"):
        default = inspect.signature(getattr(utils, name)).parameters["kinds"].default
        assert tuple(default) == (utils.CARD_WORD,), name


@pytest.mark.parametrize("slug", sorted(
    slug for slug, activity in games.ACTIVITIES.items() if not activity.ticket))
def test_no_game_deals_a_question(user_client, question_deck, slug):
    """A topic holding only questions is ticked: every game finds too few
    cards, and no question text reaches the page."""
    path = ("/quiz?topic=Interview+questions" if slug == "quiz"
            else f"/games/{slug}/play?topic=Interview+questions")
    body = user_client.get(path, follow_redirects=True).get_data(as_text=True)
    for card in QUESTIONS:
        assert card["word"] not in body, (slug, card["id"])


def test_the_word_review_never_lists_a_question(user_client, question_deck,
                                                 monkeypatch):
    import utils
    keyed = {recall.word_key(word, None): due for word, due in SCHEDULE.items()}
    monkeypatch.setattr(utils, "due_dates", lambda user_id: dict(keyed))
    monkeypatch.setattr(recall, "today", lambda: TODAY)
    body = user_client.get("/review").get_data(as_text=True)
    assert QUESTION_TEXT not in body


def test_the_word_list_and_its_csv_leave_questions_out(user_client, stub_deck):
    """The topic page reads every kind, so its word list filters them itself."""
    stub_deck(cards=[dict(q) for q in QUESTIONS] + [
        {"id": 1, "word": "delegate", "pos": "verb", "topic": "Interview questions",
         "kind": "word", "translation_ukr": "делегувати"}])
    for path in ("/flashcards/Interview%20questions/word-list",
                 "/flashcards/Interview%20questions/word-list.csv"):
        body = user_client.get(path).get_data(as_text=True)
        assert "delegate" in body, path
        assert QUESTION_TEXT not in body, path


# --- the interview review ----------------------------------------------------------

@pytest.fixture()
def interview(app_module, monkeypatch):
    """The learner's questions, a pinned today, a schedule, and a record of
    what a mark writes."""
    import utils

    written = {"answers": [], "refreshed": []}
    monkeypatch.setattr(recall, "today", lambda: TODAY)
    monkeypatch.setattr(utils, "question_cards",
                        lambda user_id: [dict(q) for q in QUESTIONS]
                        if user_id == TEST_USER_ID else [])
    keyed = {recall.word_key(word, None): due for word, due in SCHEDULE.items()}
    monkeypatch.setattr(utils, "due_dates",
                        lambda user_id: dict(keyed) if user_id else {})
    monkeypatch.setattr(utils, "record_answers",
                        lambda user_id, game, answers:
                        written["answers"].append((user_id, game, list(answers))))
    monkeypatch.setattr(utils, "refresh_schedule",
                        lambda user_id, words:
                        written["refreshed"].append((user_id, list(words))))
    return written


def test_an_anonymous_visitor_is_asked_to_sign_in(client, interview):
    body = client.get("/interview").get_data(as_text=True)
    assert "need an account" in body
    for card in QUESTIONS:
        assert card["word"] not in body


def test_the_most_overdue_question_comes_first(user_client, interview):
    body = user_client.get("/interview").get_data(as_text=True)
    assert QUESTION_TEXT in body                      # 902, three days overdue
    assert QUESTIONS[0]["word"] not in body           # due today: next
    assert "2 due today" in body and "1 new" in body
    assert QUESTIONS[3]["word"] not in body           # next week: not dealt


def test_the_answer_and_the_marks_are_behind_the_reveal(user_client, interview):
    body = user_client.get("/interview").get_data(as_text=True)
    reveal = body[body.index("<details"):body.index("</details>")]
    assert "Show my answer" in reveal
    assert QUESTIONS[1]["explanation_en"] in reveal
    assert 'name="correct" value="1"' in reveal and 'name="correct" value="0"' in reveal


def test_new_questions_follow_the_due_ones(user_client, interview, monkeypatch):
    import utils
    keyed = {recall.word_key(QUESTIONS[3]["word"], None): TODAY + timedelta(days=7)}
    monkeypatch.setattr(utils, "due_dates", lambda user_id: dict(keyed))
    body = user_client.get("/interview").get_data(as_text=True)
    assert QUESTIONS[0]["word"] in body               # the oldest new one
    assert "3 new" in body


def test_the_page_stops_when_nothing_is_left(user_client, interview, monkeypatch):
    import utils
    later = TODAY + timedelta(days=2)
    keyed = {recall.word_key(q["word"], None): later + timedelta(days=i)
             for i, q in enumerate(QUESTIONS)}
    monkeypatch.setattr(utils, "due_dates", lambda user_id: dict(keyed))
    body = user_client.get("/interview").get_data(as_text=True)
    assert "Nothing due" in body and later.isoformat() in body
    assert "<details" not in body


def test_a_mark_writes_one_self_marked_answer(user_client, interview):
    response = user_client.post("/interview/mark",
                                data={"card_id": "902", "correct": "1"})
    assert response.status_code == 302
    assert len(interview["answers"]) == 1
    user_id, game, answers = interview["answers"][0]
    assert user_id == TEST_USER_ID and game == "interview"
    assert [(card["id"], correct) for card, correct in answers] == [(902, True)]
    assert interview["refreshed"] == [(TEST_USER_ID, [(QUESTION_TEXT, None)])]


def test_i_didnt_is_a_failed_answer(user_client, interview):
    user_client.post("/interview/mark", data={"card_id": "902", "correct": "0"})
    assert [c for _card, c in interview["answers"][0][2]] == [False]


@pytest.mark.parametrize("card_id", ["999", "1", ""])
def test_a_card_that_is_not_your_question_is_not_found(user_client, interview, card_id):
    """Somebody else's question, a word card's id, nothing at all: 404, and no
    row in anybody's history."""
    response = user_client.post("/interview/mark",
                                data={"card_id": card_id, "correct": "1"})
    assert response.status_code == 404
    assert interview["answers"] == []


def test_an_anonymous_mark_is_refused(client, interview):
    response = client.post("/interview/mark", data={"card_id": "902", "correct": "1"})
    assert response.status_code == 403
    assert interview["answers"] == []


def test_a_mark_is_logged_as_one_round(user_client, interview, action_logs):
    user_client.post("/interview/mark", data={"card_id": "902", "correct": "1"})
    lines = (action_logs / "games.log").read_text(encoding="utf-8").splitlines()
    rounds = [line for line in lines if " ROUND " in line and "game=interview" in line]
    assert len(rounds) == 1 and "stage=marked" in rounds[0]
    assert " topics=1 " in rounds[0]          # a count, as every game writes it


def test_the_review_page_links_to_the_questions_for_their_owner(
        user_client, interview, stub_deck):
    stub_deck(cards=[])
    assert 'href="/interview"' in user_client.get("/review").get_data(as_text=True)


def test_the_review_page_has_no_link_for_somebody_without_questions(
        client, interview, stub_deck):
    stub_deck(cards=[])
    assert 'href="/interview"' not in client.get("/review").get_data(as_text=True)


# --- the import --------------------------------------------------------------------

@pytest.fixture()
def importer(app_module):
    scripts = Path(app_module.__file__).resolve().parent / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    import import_questions
    return import_questions


PLAIN = """# My interview questions

## What is the GIL?
A lock that lets one thread run Python bytecode at a time.
Source: Mock 2, Osambit

## Why Decimal for money?
Binary floats cannot hold 0.1 exactly.

## What does EXPLAIN show?
The plan: which index, how many rows.
"""


def test_a_three_question_file_gives_three_cards(importer):
    cards, errors = importer.parse_questions(PLAIN)
    assert errors == []
    assert [question for _h, question, _a in cards] == [
        "What is the GIL?", "Why Decimal for money?", "What does EXPLAIN show?"]
    gil = cards[0][2]
    assert gil.startswith("A lock that lets") and gil.endswith("Source: Mock 2, Osambit")
    assert "Source:" not in cards[1][2]


def test_a_question_without_an_answer_is_refused_by_name(importer):
    cards, errors = importer.parse_questions(PLAIN + "\n## What is a semaphore?\n\n")
    assert any("What is a semaphore?" in error and "no answer" in error
               for error in errors)


def test_a_question_too_long_for_a_card_is_refused_by_name(importer):
    long = "Why " + "really " * 60 + "?"
    _cards, errors = importer.parse_questions(f"## {long}\nBecause.\n")
    assert len(errors) == 1 and "more than 255" in errors[0]


def test_a_bad_file_adds_nothing(importer, tmp_path, monkeypatch, capsys):
    import utils
    saved = []
    monkeypatch.setattr(utils, "save_flashcard", lambda *a, **kw: saved.append(a) or 1)
    path = tmp_path / "bad.md"
    path.write_text(PLAIN + "\n## Empty one\n", encoding="utf-8")
    assert importer.main(["--user", "me@example.com", str(path)]) == 1
    assert saved == []
    assert "'Empty one': no answer" in capsys.readouterr().out


MOCK = """# Mock 9 (Example Corp) — the five weakest answers

## Scores per area

| Area | Score |
| --- | --- |

## The five weakest answers

### 1.

- **The question:** Why is `set(products)` failing?
- **What I said (short):** "I don't know."
- **What a strong answer contains:** `TypeError`. **Define `__hash__`** on what `__eq__` compares.
- **My better answer:**

### 2.

- **The question:** Tell me about yourself.
- **What a strong answer contains:** Two concrete offers.
"""


def test_a_mock_analysis_is_read_in_its_own_layout(importer):
    """The mock reviews' shape: the question and the strong answer, the
    file's title as the source, and nothing from the scores section."""
    cards, errors = importer.parse_questions(MOCK)
    assert errors == []
    assert [q for _h, q, _a in cards] == ["Why is `set(products)` failing?",
                                         "Tell me about yourself."]
    answer = cards[0][2]
    assert answer.startswith("`TypeError`. Define `__hash__`")   # bold dropped
    assert "I don't know" not in answer                        # what I said: not the back
    assert answer.endswith("Source: Mock 9 (Example Corp)")
