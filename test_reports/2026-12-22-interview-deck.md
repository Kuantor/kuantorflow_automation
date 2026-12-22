# Test Report — Interview questions (the interview deck)

**PRs:** kuantorflow#KF_PR + kuantorflow_automation#AT_PR · **Issue:** kuantorflow#656 · **Date:** 2026-12-22

## Summary

Interview questions become cards: the question on the front, the learner's own best answer on the back, in the learner's private topics, reviewed at `/interview` on the words' SM-2 schedule with a self-marked *I had it* / *I didn't*. No model is called anywhere. Offline: 35 new tests pass, and the full suite passes. Real MySQL: 10 new tests pass, and 164 pass across the twelve related `_db` files. Every piece of the change is proved to fail when broken (26 breaks, all caught). End to end on the local database, with a local test account: Mock-1 imported, a mark recorded and scheduled. In a real browser, the reveal shows the answer and the marks.

## What changed

- `flashcards.kind` (`word` by default, or `question`): one column, one `apply_schema.py` step.
- The deck queries return words unless asked, so no game, review, card deck or Mykola read sees a question. The topic page's word list and CSV drop them.
- Privacy guards: the import goes only into the learner's private topic, a question moves only into the owner's private topics, and a topic with questions cannot go public.
- `/interview` (`games.INTERVIEW`, self-marked, kept out of `ACTIVITIES`), linked from `/review`.
- `scripts/import_questions.py`: the ticket's `## question` layout and the mock-review layout; idempotent; a bad file adds nothing.

## Automated tests

| Run | Result |
|---|---|
| `tests/test_interview_deck.py` (new, offline) | 35 passed |
| Full offline suite, `-m "not live"` | 3404 passed, 225 skipped, 7 deselected (2:07) |
| `RUN_DB_ROUNDTRIP=1`, `test_interview_deck_db.py` + 11 related `_db` files | 164 passed, 0 skipped (5:49) |

The full suite first showed 26 failures, every one a test whose premise this change moved: the exact SQL parameters (now ending in `'word'`, read from `utils.CARD_WORD`), the fake cursor's four-column card row (a four-item row now reads as a word), `SELF_MARKED_GAMES` (now also counts `INTERVIEW`), the migrated-objects list, and the scripts list. No assertion was weakened.

## Proof that the tests fail (tools/prove_fails.py)

### Offline

| Break | Failing tests |
|---|---|
| interview counts as a checked answer (`games.py`) | `test_an_interview_answer_is_self_marked_and_interview_is_no_game`, `test_a_questions_marks_replay_to_the_schedule_a_words_ticks_would` |
| the deck query returns every kind by default (`utils.py`) | `test_the_deck_query_returns_words_unless_asked` |
| the word list keeps questions (`cards.py`) | `test_the_word_list_and_its_csv_leave_questions_out` |
| new questions come before due ones (`rounds.py`) | `test_the_most_overdue_question_comes_first`, `test_the_answer_and_the_marks_are_behind_the_reveal` |
| due questions not ordered (`rounds.py`) | `test_the_most_overdue_question_comes_first`, `test_the_answer_and_the_marks_are_behind_the_reveal` |
| the answer shown before the reveal (`templates/interview.html`) | `test_the_answer_and_the_marks_are_behind_the_reveal` |
| a mark is recorded as a game (`rounds.py`) | `test_a_mark_writes_one_self_marked_answer` |
| I didn't counts as I had it (`rounds.py`) | `test_i_didnt_is_a_failed_answer` |
| any card can be marked (`rounds.py`) | `test_a_mark_writes_one_self_marked_answer`, `test_a_card_that_is_not_your_question_is_not_found (3 cases)` |
| an anonymous mark is accepted (`rounds.py`) | `test_an_anonymous_mark_is_refused` |
| a mark is not logged (`rounds.py`) | `test_a_mark_is_logged_as_one_round` |
| no link from the review page (`templates/review.html`) | `test_the_review_page_links_to_the_questions_for_their_owner` |
| the source line is dropped (`scripts/import_questions.py`) | `test_a_three_question_file_gives_three_cards`, `test_a_mock_analysis_is_read_in_its_own_layout` |
| an empty answer is accepted (`scripts/import_questions.py`) | `test_a_question_without_an_answer_is_refused_by_name`, `test_a_bad_file_adds_nothing` |
| no length limit (`scripts/import_questions.py`) | `test_a_question_too_long_for_a_card_is_refused_by_name` |
| a bad file is half imported (`scripts/import_questions.py`) | `test_a_bad_file_adds_nothing` |
| bold left in the answer (`scripts/import_questions.py`) | `test_a_mock_analysis_is_read_in_its_own_layout` |

### Real MySQL

| Break | Failing tests |
|---|---|
| no migration step (`scripts/apply_schema.py`) | `test_an_old_database_gains_the_column_with_every_card_a_word` |
| the SQL ignores kinds (`utils.py`) | `test_the_deck_query_returns_words_unless_asked` |
| question dedupe is global (`utils.py`) | `test_the_import_dedupe_is_per_owner` |
| a word clashes with a question (`utils.py`) | `test_the_import_dedupe_is_per_owner` |
| the topic is left public (`utils.py`) | `test_the_import_files_into_a_private_topic`, `test_another_learner_sees_none_of_it`, `test_a_question_moves_only_into_its_owners_private_topics`, `test_a_topic_holding_questions_cannot_be_made_public` |
| a public topic is accepted (`utils.py`) | `test_the_import_refuses_a_public_topic` |
| question_cards ignores the owner (`utils.py`) | `test_another_learner_sees_none_of_it` |
| a question moves anywhere (`utils.py`) | `test_a_question_moves_only_into_its_owners_private_topics` |
| a topic of questions goes public (`utils.py`) | `test_a_topic_holding_questions_cannot_be_made_public` |

One gap, stated plainly: the offline `test_no_game_deals_a_question` uses a stub that applies the same default, so it guards the routes, not the default itself. The default is guarded by the signature test offline, and by the SQL test on real MySQL.

## End to end, on the local MySQL

With a local test account, demo-656@example.test.

- `import_questions.py --dry-run` on Mock-1-Weakest.md: 5 to add. The run: added 5, in a new private topic. A second run: added 0, already there 5.
- `/interview`: *5 new*, the first question shown. *I had it* gives a 302, then *4 new*. One `recall_answers` row (`interview`, 1), and a schedule row with reps 1 and an interval of 1 day, due 23 Dec. A second mark the same day leaves the schedule unchanged.
- `ROUND game=interview stage=marked topics=1 asked=1 correct=1` in `games.log`. That check found a bug: `topics` was written as a list, where every game writes a count. Fixed, and now pinned by a test.
- Quiz on the topic shows no question; an anonymous visitor sees none; `/review` links to `/interview`.

## Browser

The real rendered `/interview` page, opened in the preview pane: the question, then *Show my answer*. Clicking it shows the answer, its `Source: Mock 1 (Sigma Software)` line, and the two buttons. It needs no script (`<details>`).

## Not covered

The topic page shows a question in the word-card layout, and the home page's topic count includes questions. Both are left on purpose and listed in the PR.
