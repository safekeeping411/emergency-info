"""A detailed progress log for make-stick.py and stage.py, to watch from another terminal (DEV 2026-12-14):

    tail -f <build folder>/work/make-stick/progress.log

One line per event: the clock time, the time since this run started (make-stick's run, also in the programs it
starts, through START_ENV), which program wrote it, and what
happened (a step starting or ending, a command, a file starting, being downloaded or checked, finishing).
While files are open, a "still running" line every HEARTBEAT seconds says what each one is doing and how
far it got, so a quiet terminal can be told apart from a stuck one.

The file is named by the variable INFO_PREPPER_PROGRESS_LOG (make-stick.py sets it for every command it runs,
also inside the rootless container); without it nothing is written. Each line is appended and flushed on its
own, so several programs can write the same file. Writing never stops a build: errors are ignored.
Standard library only.
"""

import os
import threading
import time

ENV = "INFO_PREPPER_PROGRESS_LOG"
START_ENV = "INFO_PREPPER_PROGRESS_START"   # the run's start (seconds since 1970), set by begin()
HEARTBEAT = 30            # seconds between "still running" lines

_LOCK = threading.Lock()


def path():
    return os.environ.get(ENV) or ""


def begin(target):
    """Start a run: log to target from now on, here and in every program started from here."""
    os.environ[ENV] = str(target)
    os.environ[START_ENV] = f"{time.time():.3f}"


def end():
    os.environ.pop(ENV, None)
    os.environ.pop(START_ENV, None)


def since_start():
    try:
        return max(0.0, time.time() - float(os.environ[START_ENV]))
    except (KeyError, ValueError):
        return time.monotonic() - _PROCESS_START


_PROCESS_START = time.monotonic()


def elapsed(seconds):
    """1:02:03 / 2:03 style."""
    seconds = int(round(seconds))      # 2.0 s measured as 1.9999999 s is 0:02, not 0:01
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def size(n):
    """Decimal, like the rest of the project (1 GB = 1,000,000,000 bytes)."""
    n = float(n or 0)
    for unit, step in (("GB", 1e9), ("MB", 1e6), ("kB", 1e3)):
        if n >= step:
            return f"{n / step:.2f} {unit}" if unit == "GB" else f"{n / step:.1f} {unit}"
    return f"{int(n)} B"


def log(who, message):
    """Append one line (several for a message with line breaks): time, time since start, who, message."""
    target = path()
    if not target:
        return
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    since = elapsed(since_start())
    lines = str(message).splitlines() or [""]
    text = "".join(f"{stamp} +{since:>8} {who:<10} {line}\n" for line in lines)
    with _LOCK:
        try:
            os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
            with open(target, "a", encoding="utf-8") as f:
                f.write(text)
        except OSError:
            pass


class Heartbeat:
    """Calls report() every `every` seconds in a background thread until stop(); report() returns the lines to
    log (an empty list logs nothing). Used while downloads, the index or the boot system build run quietly."""

    def __init__(self, who, report, every=None):
        self.who, self.report = who, report
        self.every = HEARTBEAT if every is None else every
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        if not path():
            return self
        self.thread = threading.Thread(target=self._run, name=f"progress-{self.who}", daemon=True)
        self.thread.start()
        return self

    def _run(self):
        while not self.stop_event.wait(self.every):
            try:
                lines = self.report()
            except Exception as e:             # pylint: disable=broad-except  # a log must never stop a build
                lines = [f"(progress report failed: {e})"]
            for line in lines:
                log(self.who, line)

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)
            self.thread = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
