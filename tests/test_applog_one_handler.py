"""One handler per log file, however many threads write first (kuantorflow#672).

The local dev server wrote each line of `requests.log` four or five times: one
refused POST on 18 Dec left four identical `CSRF-REFUSED` lines and four
identical `REQUEST` lines, `ms=` and all. One record, several handlers.

`applog._logger()` configures a logger on first use: it checks `_configured`,
builds a `TimedRotatingFileHandler`, adds it, and only then records the logger
as configured. `app.run()` serves each request on its own thread, and a page
load sends several at once -- the stylesheet, the scripts, the visit check-in --
so after a start or a reload several threads reached the check together, all
saw "not configured", and each added a handler. The logger kept that many for
the life of the process, which is why the local log runs in blocks of 1, 4 and
5 lines per request. `test_request_log.py` passed throughout: its requests come
one at a time.

The window is real but narrow, so these tests widen it: the handler's
constructor sleeps, as a slow disk would. That makes the race certain without
the lock and changes nothing with it.
"""

import logging
import threading
import time

import pytest

import applog
import web

THREADS = 8


@pytest.fixture
def slow_handler(monkeypatch):
    """A handler that takes a moment to build, so racing threads overlap.

    Returns the list of handlers built, so a test can count them.
    """
    real = applog.TimedRotatingFileHandler
    built = []

    class Slow(real):
        def __init__(self, *args, **kwargs):
            time.sleep(0.05)
            super().__init__(*args, **kwargs)
            built.append(self)

    monkeypatch.setattr(applog, "TimedRotatingFileHandler", Slow)
    return built


def _together(target):
    """Run `target(i)` on THREADS threads released at the same moment."""
    barrier = threading.Barrier(THREADS)
    errors = []

    def run(i):
        try:
            barrier.wait()
            target(i)
        except Exception as error:   # noqa: BLE001 - reported below
            errors.append(error)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(THREADS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors, errors


def _lines(directory, name):
    path = directory / f"{name}.log"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def test_threads_racing_the_first_write_leave_one_handler(slow_handler,
                                                          action_logs):
    _together(lambda i: applog._write("race", "RACE", n=i))

    assert len(logging.getLogger("kuantorflow.race").handlers) == 1
    lines = _lines(action_logs, "race")
    assert len(lines) == THREADS, "one line per write, not one per handler"
    assert sorted(line.rsplit("n=", 1)[1] for line in lines) == \
        sorted(str(i) for i in range(THREADS))


def test_a_racing_thread_does_not_rebuild_a_configured_logger(slow_handler,
                                                             action_logs):
    """Taking turns is not enough: a thread that waited for the lock must see
    the logger is now configured, not tear the handler down and build another.
    One logger would still end with one handler, but each rebuild closes the
    handler under any thread writing through it, and that line can be lost."""
    _together(lambda i: applog._write("race", "RACE", n=i))

    assert len(slow_handler) == 1


def test_concurrent_first_requests_write_one_line_each(slow_handler,
                                                       action_logs):
    """The bug as it was seen: a burst of requests right after a (re)start.

    `action_logs` points LOGS_DIR at a fresh directory, so the requests logger
    is reconfigured on the first of these requests -- the state a reload
    leaves it in.
    """
    rids = [None] * THREADS

    def get(i):
        response = web.app.test_client().get("/robots.txt")
        rids[i] = response.headers["X-Request-ID"]

    _together(get)

    lines = _lines(action_logs, applog.REQUESTS)
    assert len(lines) == THREADS
    assert sorted(line.rsplit("rid=", 1)[1] for line in lines) == sorted(rids)
    assert len(logging.getLogger(f"kuantorflow.{applog.REQUESTS}").handlers) == 1


def test_the_agent_logs_copy_one_handler(slow_handler, action_logs):
    """`attach_agent_logs()` copies mykola's handlers to ai_agent's loggers,
    so a duplicate there would be copied too."""
    _together(lambda i: applog.attach_agent_logs())

    assert len(logging.getLogger(f"kuantorflow.{applog.MYKOLA}").handlers) == 1
    for name in applog.AGENT_LOGGERS:
        assert len(logging.getLogger(name).handlers) == 1, name
