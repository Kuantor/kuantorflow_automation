# Test Report — Readable AI failures and the paid-feature pause

**PRs:** kuantorflow#665 + kuantorflow_automation#249 (#664, merged) · kuantorflow#666 + kuantorflow_automation#250 (#663) · **Issues:** kuantorflow#664, kuantorflow#663 · **Date:** 2026-12-17

## Summary

The API key was revoked on 15 Dec 2026, and a word lookup then showed learners Anthropic's raw error. #664 makes every failed AI call show a sentence and log the real error. #663 adds one switch, `PAID_PAUSED=1` in `kuantorflow/.env`, that pauses every paid AI feature and puts a banner on every page. Offline: all new tests pass, the full suite passes, and every piece of both changes is proved to fail when broken. Production, 17 Dec 2026: every check passes, with the revoked key, while paused, and with the new key; the pause made no call to Claude, and the first calls on the new key cost about 4 cents.

## What changed

**#664: a failed AI call shows a sentence, never the raw error**

- The Claude translator's failure degrades the lookup to #349's dictionary-only card, instead of escaping to the page.
- `parsers.LearnerError` marks the messages written for the learner. The home page's catch-all shows only those. Anything else is logged and becomes a plain sentence. A damaged upload gets a message of its own.
- `billing.key_rejected()` and `key_notice()` sit beside the credit case from #99.
- Mykola's chat maps every failure through one `_chat_failure()`, and logs `CHAT-FAILED` to `mykola.log`. Before this, an API error in the chat was logged nowhere.

**#663: `PAID_PAUSED=1` pauses every paid feature**

- `billing.paused()` reads the switch. `billing.claude_available()` (a key and no pause) is asked by:
  - generation (the reader and the topic builder);
  - the translator list;
  - the glued-translation split;
  - the Quiz's verdict call.
- Mykola: the widget is hidden. The chat, stream, recap and chat page refuse before any quota is claimed, with a `PAUSED` line in `mykola.log`.
- A yellow banner on every page names what is off.
- Docs: the user guide (and its PDF), the deploy runbook, `.env.example` and `CLAUDE.md`.

## Automated tests

- **#664:** `tests/test_readable_api_failures.py`, 26 tests. Written first: 21 of the first 22 failed before the fix.
- **#663:** `tests/test_paid_pause.py`, 33 tests.
- **Suite result:** `pytest -m "not live"`. After #664: **3301 passed**, 215 skipped, 7 deselected. After #663: **3336 passed**, 215 skipped, 7 deselected. The skips are the real-MySQL tier; neither change touches SQL.
- **Each piece proved to fail** with `tools/prove_fails.py`: 13 + 2 breaks for #664 and 16 for #663, all caught. The tables are in kuantorflow#665 and #666. The first #663 run exposed two vacuous tests (the split and the recap), which were rewritten before the final run.

## Manual & browser verification

**Local, preview pane, 17 Dec 2026**, with `PAID_PAUSED=1` added to the local `.env` (restored byte for byte afterwards). No API call was made.

- Paused, `/` and `/help`: the banner shows the full notice in yellow, 56 px tall at desktop width. The *Read a text* and *Build a topic* panels are absent, and so is Mykola's launcher.
- Paused, 375 px wide: the banner fits (16–359 px, 140 px tall), with no horizontal overflow.
- Not paused, after a restart: no banner, both panels present, Mykola's launcher present.

**Production, PythonAnywhere, 17 Dec 2026**, checked by Anton in the browser and the PA console; times are UTC.

Each line is check → expected → observed.

1. Deployed `main` with #665 and #666, then reloaded → the site loads → **Pass** (17 Dec, 03:33 UTC). The new code is running: the log line in check 3 carries #664's `Claude did not answer:` prefix, which only the new `_claude_dictionary` writes.
2. Key still revoked, switch off: word lookup → a dictionary-only card with "No translation service is answering…", no `Error code` and no `x-api-key` → **Pass**. The review popup for *test* opened under the topic *General knowledge* with the notice "No translation service is answering just now. These cards have their English explanation and examples but no translations…" and no raw error.
   - The same state, a message to Mykola ("hi") → the key notice, not the raw 401 → **Pass**. The widget answered in its error bubble: "This part of the site runs on Claude, and it cannot reach Claude just now. Trying again will not help until that is fixed — please email" the support address "and it will be sorted out."
   - Same message, `mykola.log` → a `CHAT-FAILED` line → **Pass**. `2026-12-17 03:33:22 CHAT-FAILED stream=yes status=401 error='AuthenticationError: Error code: 401 … invalid x-api-key …'`, with the signed-in user and the request's `rid`. Before #664 this failure was logged nowhere.
3. Same lookup, `dict.log` → a line containing `invalid x-api-key` → **Pass**. Looking up *test* wrote two `TRANSLATE … provider=claude` lines, one for `lang=uk` and one for `lang=ru`, each with `pos_count=0` and `error='Claude did not answer: Error code: 401 … authentication_error … invalid x-api-key'`, under one `rid`. Anthropic refused both requests, so nothing was billed.
4. Switch on (`PAID_PAUSED=1`, reload): the banner on `/`, `/help`, `/progress` → present → **Pass**. The yellow banner with the full notice sits above *Browse flashcards* on `/`, and is on `/help` and `/progress` too.
5. Paused: Mykola's button, *Read a text*, *Build a topic* → all absent → **Pass**.
6. Paused: a word lookup → a dictionary-only card, no new line in `model_usage.log` → **Pass** on screen: *wood* (adjective) came back with the Wiktionary explanation "Mad, insane, crazed." and the no-translation notice. Usage log: **Pass**, see below.
7. Paused: a Quiz round with a synonym answer → marked wrong by the exact rule, no new `MODEL-USAGE` line → **Pass** on screen: for *aesthetic*, the answer «естетика» (close in meaning, not the card's translation) was marked wrong. Usage log: **Pass**, see below.
8. Paused: `curl` POST to `/mykola/chat` from the PA console → 503 with the pause notice, and a `PAUSED feature=chat` line in `mykola.log` → **Pass** for the refusal: the reply was `{"error":"AI features are paused for maintenance: …"}`, the full notice, and the request never reached the model. Log line: **Pass**, `2026-12-17 03:43:49 PAUSED feature=chat user=anonymous rid=00ac034a` (`curl` is not signed in).
   - Usage on 17 Dec, after checks 6 and 7 (03:44 UTC): `MODEL-USAGE` lines in `model_usage.log` **0**, Mykola's `in=… out=…` usage lines in `mykola.log` **0**. A caveat: with the key revoked, a call that was made would also have failed and written no usage line, so this count cannot by itself tell "not called" from "called and refused". That the paused paths build no client at all is proved offline (`test_paid_pause.py`, the split and Quiz tests). In production, the direct evidence is `dict.log`: the paused lookup of *wood* should have no `TRANSLATE … provider=claude` line, unlike *test* in check 3. → **Pass**: `grep "TRANSLATE word=wood" dict.log` found nothing. While paused the translator list is empty, so `lookup_word` attempts no translator at all and writes no `TRANSLATE` line; Claude was never asked.
9. Switch off (line removed, reload) → banner gone, panels and Mykola back → **Pass**. After the new key went in and the line was removed, *Generate a text* and Mykola's chat both answered (check 10), which they cannot do while the panel and the widget are hidden.
10. A new key (`kf-pythonanywhere`, created 17 Dec, in `kuantorflow/.env` with its copy in `ai_agent/.env`), the pause off: a generated text, one lookup and one Mykola message → each writes its usage line → **Pass**:
    - `04:02:35` Mykola, first message of a chat: `in=2 out=31 cache_write=5933 cache_read=0 stop=end_turn` (Opus 5), about 3.8 ¢.
    - `04:03:30` `feature=generate`: `in=355 out=206 stop=end_turn` (Haiku 4.5), about 0.14 ¢.
    - `04:05:00` and `04:05:01` `feature=translate`, one `rid`, one line per language: `in=486 out=36` and `in=486 out=34`, about 0.13 ¢ together.

## Result

**Pass.** Both changes behave on PythonAnywhere as they do offline and locally. With the key revoked, the learner saw a sentence in the lookup and in Mykola's chat, and the real error went to `dict.log` and `mykola.log`. With `PAID_PAUSED=1`, the banner, the hidden widget and panels, the dictionary-only lookup, the exact-rule Quiz and the server-side chat refusal all worked, and `dict.log` shows the paused lookup never reached a translator. With the new key and the pause off, every paid feature tried answered and logged its usage.

Follow-ups noted while working:
- The new keys are one per place: `kf-pythonanywhere` on PA, `kf-local` on the development machine. During these checks each was also copied into the sibling `ai_agent/.env`, as the runbook then required. Later the same day Anton removed that copy, and kuantorflow#667 makes `kuantorflow/.env` the only file, so a rotation is one file and a Reload.
- With the key line removed entirely (not revoked), the Anthropic SDK fails before any request with a non-status error. Mykola then says "could not answer just now, please try again" rather than the key notice. The pause is the intended lever for that state.
