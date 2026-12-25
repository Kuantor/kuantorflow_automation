# kuantorflow_automation

Tests, database backup and maintenance scripts for
[KuantorFlow](https://github.com/Kuantor/kuantorflow). The app's own repo holds
no tests: the regression suite that guards its behavior lives here, together
with the nightly MySQL backup, the admin's one-off scripts, and the tool that
proves each new test can fail.

## What is in this repo

| Folder | What it holds |
|---|---|
| `tests/` | The pytest suite: about 3,500 tests in 208 files, one file per feature or ticket. |
| `tools/` | `prove_fails.py`: breaks the code a test guards, one piece at a time, and checks that a test fails each time (kuantorflow#569). |
| `backup/` | `backup_db.py` and `restore_db.py` for the MySQL database. See [`backup/README.md`](backup/README.md). |
| `maintenance/` | One-off admin scripts: block or unblock an account, delete an account, and data cleanups for older cards. Each one's docstring names its ticket and how to run it; the data cleanups have a dry run. |
| `test_reports/` | Verification reports for significant PRs, Markdown plus PDF. |
| `docs/` | The test catalog and `check_catalog.py`, which compares it with the suite. |
| `presentation/` | Helpers for building talk decks and reading `.pptx` / `.docx` files. See [`presentation/README.md`](presentation/README.md). |

## Three tiers of tests

| Tier | What it does | Needs |
|---|---|---|
| **App tests** (`tests/test_*.py`, the default) | Import the Flask app from the kuantorflow repo and exercise its routes, with the database and every outside service stubbed. Fully offline; never writes anywhere. | The kuantorflow repo checked out (see *Setup*) |
| **Real-MySQL tests** (`tests/test_*_db.py`, marker `db`) | Run the app's SQL against a scratch database they build on the local MySQL, because the offline fakes agree with any clause. | `RUN_DB_ROUNDTRIP=1` and a local MySQL in `.env` |
| **Live site tests** (`tests/test_live_site.py`, marker `live`) | Read-only HTTP checks against the deployed site: it is up and open, HTTPS is forced, and `robots.txt`, the static assets and the link-preview tags are served. | `SITE_URL` in `.env` |

The app tests cover the whole site: word lookup and the review popup, card
editing, moving and deleting, topics and their visibility, the ten games and
recall scheduling, My progress, Mykola's widget and the tools the app gives
him, the daily ceilings on paid calls, accounts and blocking, settings, the
logs, the user guide, and the schema migrations. The file names say which;
`grep -l` over `tests/` finds the tests for a ticket number.

## Setup

```powershell
cd C:\Users\38050\Documents\!Projects\automation\kuantorflow_automation
python -m venv venv
.\venv\Scripts\pip install -r requirements.txt
copy .env.example .env    # then edit .env: SITE_URL, KUANTORFLOW_PATH, DB_*
```

`.env` is gitignored, so no credential reaches the repository.

The app tests find the kuantorflow repo through `KUANTORFLOW_PATH` in `.env`.
By default they expect it at `..\..\kuantorflow`, that is
`!Projects\kuantorflow`: this repo is checked out one level deeper, in
`!Projects\automation\`.

## Running

```powershell
.\venv\Scripts\python -m pytest -q tests/test_<x>.py tests/test_<neighbour>.py   # targeted: the default
.\venv\Scripts\python -m pytest -q -m "not live"                                 # the full offline suite, ~2 min
$env:RUN_DB_ROUNDTRIP = "1"; .\venv\Scripts\python -m pytest -q -rs tests/test_<x>_db.py   # real MySQL
.\venv\Scripts\python -m pytest tests/test_live_site.py                          # the deployed site
```

- **Targeted by default:** the test file for the change plus the files it could
  affect. Run the full offline suite when shared code changes (`web.py`,
  `utils.py`, `parsers.py`, `rounds.py`, the schema) or when a change's reach
  is unclear.
- **Run the real-MySQL tier when the change is SQL.** Without
  `RUN_DB_ROUNDTRIP=1` every `*_db.py` test **skips silently**, and "7
  skipped" looks green. Keep `-rs` and read the summary line.
- **Run the live tests from here, not from PythonAnywhere.** A check run on the
  deployment host may never leave its own network, so it cannot tell you the
  site is reachable from outside, which is the one thing it is for. Run them
  right after clicking Reload.
- **Name the live file, not the marker.** `-m live` deselects only after pytest
  has imported every test module, so the app-level files are imported anyway
  and fail on a machine without the app's dependencies. The live file needs
  only `pytest` and `requests`, and `test_live_tests_need_no_app.py` keeps it
  that way. Without `SITE_URL` all of its tests skip silently too.

## Proving a test can fail

A test written straight after the code passes by construction, so a green run
cannot tell "catches the bug" from "cannot fail". Every new test is proven
with `tools/prove_fails.py`: a spec lists one break per piece of the change,
the tool applies each break, runs the tests, and restores the file from the
text it saved, never from git.

```powershell
.\venv\Scripts\python tools/prove_fails.py path/to/spec.py --markdown
```

`--markdown` prints the table that goes into the PR. A break that no test
catches is either a vacuous test or a wrong break, and the tool says so.

## Database backup

`backup/backup_db.py` writes a gzip-compressed `mysqldump` (`.sql.gz`), keeps
the newest few, and can run nightly as a PythonAnywhere scheduled task.
`backup/restore_db.py` loads one back. [`backup/README.md`](backup/README.md)
has the format, the configuration and the scheduled-task setup.

```powershell
.\venv\Scripts\python backup/backup_db.py    # write one backup now
```

## The test catalog

`docs/test-catalog.md` describes every test in one sentence. It was last
regenerated in August 2026, when the suite was much smaller, so treat it as
history rather than an index. `docs/check_catalog.py` lists where it and the
suite disagree.

## There is no keyword gate

The site once sat behind an "Enter keyword" screen. kuantorflow#199 removed
it, so a scripted session just makes the request, and
`tests/test_the_site_is_open.py` asserts that the site stays open. What bounds
it now is a daily ceiling on each paid action.

## License

© 2026 Anton Kuznietsov. All rights reserved. The code is public for reading and review.
