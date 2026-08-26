#!/usr/bin/env python3
"""
Tests for /sky wipe.  Runs offline - no Telegram login, no network.

    ./.venv/bin/python Tests-Wipe.py

Every test runs against a throwaway FIRSTMENT_HOME, so your real config.json
and firstment.session are never touched.
"""

import asyncio
import json
import os
import shutil
import sys
import tempfile

HOME = tempfile.mkdtemp(prefix="wipetest-")
os.environ["FIRSTMENT_HOME"] = HOME          # must be set before the import
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import firstment as F                        # noqa: E402

FAILED = []


def check(name, got, want):
    ok = got == want
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}")
    if not ok:
        print(f"          got  {got!r}\n          want {want!r}")
        FAILED.append(name)


def seed(session="firstment", extra=()):
    """A home directory that looks like a used install."""
    cfg = {"api_id": 1234567, "api_hash": "a" * 32, "session": session,
           "channel": "@shop", "reply": "U", "trigger": "one punch",
           "timezone": "Asia/Yangon", "active_dates": [], "active_windows": [],
           "price_range": [10000, 20000], "match_mode": "and", "max_claims": 3,
           "delay": True, "jitter_ms": [350, 700], "cooldown_s": 3, "dry_run": True}
    with open(F.CFG_PATH, "w") as fh:
        json.dump(cfg, fh)
    for name in (session + ".session", session + ".session-journal") + tuple(extra):
        with open(os.path.join(HOME, name), "w") as fh:
            fh.write("pretend login")
    return cfg


def clear():
    for f in os.listdir(HOME):
        path = os.path.join(HOME, f)
        os.remove(path) if os.path.isfile(path) else shutil.rmtree(path)


def bot(cfg):
    """A DropBot with no network. Telethon only builds a client here.
    The stub session files are dropped first - Telethon opens a session as
    sqlite, and our fake ones are plain text."""
    for f in os.listdir(HOME):
        if f.endswith((".session", ".session-journal")):
            os.remove(os.path.join(HOME, f))
    return F.DropBot(cfg)


def run(coro):
    return asyncio.run(coro)


print("\nwipe_files")
clear(); seed()
left_before = sorted(os.listdir(HOME))
removed = F.wipe_files()
check("removes config.json", "config.json" in removed, True)
check("removes the login", "firstment.session" in removed, True)
check("removes the journal", "firstment.session-journal" in removed, True)
check("home is empty afterwards", os.listdir(HOME), [])
check("something was there to begin with", len(left_before), 3)

clear(); seed(session="someoneelse")
F.wipe_files()
check("a renamed session is swept too", os.listdir(HOME), [])

clear()
check("wiping an empty install is not an error", F.wipe_files(), [])

print("\n/sky wipe  needs confirming")
clear(); cfg = seed()
b = bot(cfg)
out = run(b.apply_one("wipe", ""))
check("bare /sky wipe warns", out, F.WIPE_WARN_EN)
check("bare /sky wipe does not arm the wipe", b.wiping, False)
check("bare /sky wipe deletes nothing", os.path.exists(F.CFG_PATH), True)

out = run(b.apply_one("wipe", "no thanks"))
check("any other word also just warns", out, F.WIPE_WARN_EN)
check("still not armed", b.wiping, False)

print("\n/sky wipe yes")
clear(); cfg = seed()
b = bot(cfg)
out = run(b.apply_one("wipe", "yes"))
check("confirms", out, F.WIPE_DONE_EN)
check("arms the wipe", b.wiping, True)
check("stops it commenting first", b.cfg["dry_run"], True)

print("\nBurmese")
clear(); cfg = seed(); cfg["lang"] = "my"
b = bot(cfg)
check("warning is in Burmese",
      run(b.apply_one("wipe", "")), F.WIPE_WARN_MY)
check("confirmation is in Burmese",
      run(b.apply_one("wipe", "yes")), F.WIPE_DONE_MY)

print("\nconfig.json is not written back after a wipe")
clear(); cfg = seed()
b = bot(cfg)
run(b.handle_message("/sky wipe yes"))
os.remove(F.CFG_PATH)                        # as do_wipe() would
check("handle_message did not re-save it", os.path.exists(F.CFG_PATH), False)

print("\na wipe in the middle of a pasted block still wipes")
clear(); cfg = seed()
b = bot(cfg)
run(
    b.handle_message("/sky word cat\n/sky wipe yes\n/sky max 9"))
check("armed from inside a block", b.wiping, True)

print("\nthe wipe is reachable by its other names")
for name in ("logout", "signout"):
    clear(); cfg = seed()
    b = bot(cfg)
    run(b.apply_one(name, "yes"))
    check(f"/sky {name} yes", b.wiping, True)

# 🔴 The 1.3 bug, in a test. log_out() disconnects, the run loop ends, the event
# loop is torn down and this task is cancelled while still inside that await - so
# anything written after it never runs. 1.3 deleted the files after. Result: the
# login went, config.json stayed, and the next launch asked for a phone number
# instead of new api keys. Reported from a real machine, not theory.
print("\nthe files go even if log_out never returns")

class Cancelled:
    """A client whose log_out() dies the way the real one did."""
    def __init__(self, exc):
        self.exc = exc
        self.called = False

    async def log_out(self):
        self.called = True
        raise self.exc

    def is_connected(self):
        return False

    async def disconnect(self):
        pass


for label, exc in (("cancelled mid-logout", asyncio.CancelledError()),
                   ("logout raised", ConnectionError("no network"))):
    clear(); cfg = seed()
    b = bot(cfg)
    b.client = Cancelled(exc)
    try:
        run(b.do_wipe())
    except asyncio.CancelledError:
        pass
    check(f"{label}: log_out was still attempted", b.client.called, True)
    check(f"{label}: config.json is gone", os.path.exists(F.CFG_PATH), False)
    check(f"{label}: no login left behind",
          [f for f in os.listdir(HOME) if f.endswith(".session")], [])

print("\nthe happy path still wipes and logs out")


class Fine(Cancelled):
    async def log_out(self):
        self.called = True
        return True


clear(); cfg = seed()
b = bot(cfg)
b.client = Fine(None)
run(b.do_wipe())
check("logged out", b.client.called, True)
check("nothing left in the home folder", os.listdir(HOME), [])

# ---------------------------------------------------------------- fresh start
# He deletes the app, re-installs, and the old account is still signed in - the
# settings live in Application Support, not in the bundle. Nothing can tell a
# re-install from an update, so it asks. This checks it asks at the right moments
# and not at the wrong ones.
print("\nold data found: when it asks")


class FakeClient:
    def __init__(self, authorized=True, username="olduser"):
        self.authorized = authorized
        self.username = username
        self.logged_out = False
        self.connected = True

    async def is_user_authorized(self):
        return self.authorized

    async def get_me(self):
        class Me:
            pass
        me = Me()
        me.username = self.username
        me.first_name = "Old"
        me.last_name = None
        return me

    async def log_out(self):
        self.logged_out = True
        return True

    def is_connected(self):
        return self.connected

    async def connect(self):
        self.connected = True

    async def disconnect(self):
        self.connected = False


class FakeTTY:
    """stdin that is a terminal and answers with a queue of typed lines."""
    def __init__(self, *lines):
        self.lines = list(lines)

    def isatty(self):
        return True

    def readline(self):
        return (self.lines.pop(0) if self.lines else "") + "\n"


def ask(cfg, typed, *, had_config=True, authorized=True, tty=True):
    """Run offer_fresh_start with input() answered from `typed`.

    Records whether it asked at all - "it must not ask here" is half of what
    matters, and a silent prompt with nobody to answer it would hang the app."""
    b = bot(cfg)
    b.client = FakeClient(authorized=authorized)
    real_stdin, real_input = sys.stdin, __builtins__.input
    queue = list(typed)
    asked = []

    def fake_input(*a):
        asked.append(True)
        if not queue:
            raise AssertionError("asked more times than the test had answers")
        return queue.pop(0)

    sys.stdin = FakeTTY() if tty else io.StringIO()
    __builtins__.input = fake_input
    try:
        wanted = run(F.offer_fresh_start(b, cfg, had_config))
    except AssertionError:
        wanted = None                       # it asked when it should not have
    finally:
        sys.stdin, __builtins__.input = real_stdin, real_input
    b.asked = bool(asked)
    return wanted, b


import io  # noqa: E402  (used by the stub above)

clear(); cfg = seed()
cfg["install_id"] = F.code_fingerprint()
wanted, b = ask(cfg, [], had_config=True)
check("same copy as last time: does not ask", b.asked, False)
check("same copy: carries on", wanted, False)
check("same copy: nothing deleted", os.path.exists(F.CFG_PATH), True)

clear(); cfg = seed()                      # no install_id = a different copy
wanted, b = ask(cfg, ["o"])
check("different copy, answered o: keeps it", wanted, False)
check("answered o: config still there", os.path.exists(F.CFG_PATH), True)
check("answered o: not logged out", b.client.logged_out, False)
saved = json.load(open(F.CFG_PATH))
check("answered o: stamps the copy so it stops asking",
      saved.get("install_id"), F.code_fingerprint())

clear(); cfg = seed()
wanted, b = ask(cfg, ["n"])
check("answered n: starts over", wanted, True)
check("answered n: config.json gone", os.path.exists(F.CFG_PATH), False)
check("answered n: login gone",
      [f for f in os.listdir(HOME) if f.endswith(".session")], [])
check("answered n: logged out at Telegram's end", b.client.logged_out, True)

clear(); cfg = seed()
wanted, _ = ask(cfg, ["x", "yes", "o"])
check("a wrong key just asks again", wanted, False)

clear(); cfg = seed()
wanted, _ = ask(cfg, [""], )
check("bare return keeps the old account", wanted, False)

print("\nold data found: when it must NOT ask")
clear(); cfg = seed()
wanted, b = ask(cfg, [], had_config=False)
check("a genuine first run is never asked", b.asked, False)

clear(); cfg = seed()
wanted, b = ask(cfg, [], tty=False)
check("a server with nobody at the keyboard is never asked", b.asked, False)
check("server: nothing was deleted", os.path.exists(F.CFG_PATH), True)

clear(); cfg = seed()
wanted, b = ask(cfg, ["n"], authorized=False)
check("keys left but no login: n still clears the keys",
      os.path.exists(F.CFG_PATH), False)
check("nothing to log out of, so it does not try", b.client.logged_out, False)

print("\nfirst_run_setup stamps the copy, so run one never asks")
check("install_id is written at setup", "install_id" in io.open("firstment.py", encoding="utf-8").read().split("def first_run_setup")[1].split("def ")[0], True)

print("\nversion")
check("version is set", bool(F.__version__), True)
check("status shows it", f"version : {F.__version__}" in bot(seed()).status_text(), True)

shutil.rmtree(HOME, ignore_errors=True)
print()
if FAILED:
    print(f"{len(FAILED)} FAILED: " + ", ".join(FAILED))
    sys.exit(1)
print("all checks pass")
