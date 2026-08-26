#!/usr/bin/env python3
"""
firstment - first-reply claimer for Telegram channel comment threads.

Watches a channel. When a post matches the trigger, drops a comment
("u" by default) into that post's discussion thread as fast as possible.

Runs as a USERBOT: it logs in as your own account, not a bot account.

  python dropbot.py --login     one-time phone login, writes <session>.session
  python dropbot.py --check     resolve channel + thread group, print diagnostics
  python dropbot.py             run (dry_run in config decides if it really sends)
"""

import argparse
import asyncio
import glob
import json
import os
import random
import re
import sys
import time
from datetime import datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

from telethon import TelegramClient, events, utils
from telethon.tl import functions, types

__version__ = "1.5"     # the one place the version is written. /sky status reads it.

HERE = os.path.dirname(os.path.abspath(__file__))
# Inside the macOS app the code is read-only, so settings and the login live in
# ~/Library/Application Support/Firstment. Run as a plain script and they sit
# next to the script, as you would expect.
HOME_DIR = os.environ.get("FIRSTMENT_HOME") or HERE
os.makedirs(HOME_DIR, exist_ok=True)
CFG_PATH = os.path.join(HOME_DIR, "config.json")   # overridable with --config


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def code_fingerprint():
    """Identifies the copy of the program that is running right now.

    A newly downloaded copy has a new inode and a new timestamp, so this changes.
    Launching the same copy again does not.

    🔴 It cannot tell an update from a fresh install, and nothing can: deleting a
    .app leaves nothing behind to notice, and both cases end with a new bundle in
    the same place. So the program does not guess and wipe - it asks, once, at the
    only moment the answer could have changed."""
    try:
        here = os.path.abspath(__file__)
        st = os.stat(here)
        return f"{here}:{st.st_ino}:{int(st.st_mtime)}"
    except OSError:
        return ""


def wipe_files(cfg=None):
    """Delete the settings and the Telegram login. Nothing about the old account
    is kept - switching account means setting up again from scratch, which is rare
    enough that a backup would only be one more copy of a password lying around."""
    if cfg is None and os.path.exists(CFG_PATH):
        try:
            with open(CFG_PATH) as fh:
                cfg = json.load(fh)
        except Exception:
            cfg = None

    targets = [CFG_PATH]
    for name in {"firstment", str((cfg or {}).get("session") or "firstment")}:
        targets += [os.path.join(HOME_DIR, name + ext)
                    for ext in (".session", ".session-journal")]
    # sweep the folder too, so no login file can survive a renamed session
    targets += glob.glob(os.path.join(HOME_DIR, "*.session"))
    targets += glob.glob(os.path.join(HOME_DIR, "*.session-journal"))

    removed = []
    for path in dict.fromkeys(targets):          # de-duplicate, keep order
        if not os.path.exists(path):
            continue
        try:
            os.remove(path)
            removed.append(os.path.basename(path))
        except OSError as exc:
            log(f"could not remove {os.path.basename(path)}: {exc}")
    return removed


# Money in these channels is written every possible way - 11,000ks / 15000mmk /
# 15000 ကျပ် / "price : 7500" / "စျေးက 15000 ပါ". So don't chase units at all:
# any number of 1000 or more is a price. Smaller numbers are dates, counts, sizes.
MIN_PRICE = 1000

# A comma only counts as a thousands separator when exactly 3 digits follow it,
# so "Aug 25,26&27" reads as 25, 26, 27 - not as 2,526.
_RX_NUM = re.compile(r"\d{1,3}(?:,\d{3})+|\d+")
_RX_K = re.compile(r"(\d{1,3})\s*k(?![a-z\u1000-\u109f\d])", re.I)   # 15k -> 15000


def prices_in(text):
    """Every plausible price in a post: any number >= 1000, plus 'k' shorthand."""
    text = text or ""
    out = {int(m.group(0).replace(",", "")) for m in _RX_NUM.finditer(text)}
    out |= {int(m.group(1)) * 1000 for m in _RX_K.finditer(text)}
    return sorted(v for v in out if v >= MIN_PRICE)


WELCOME = """
=========================================================
  SKY'S FIRST COMMENT - first time setup
=========================================================

  Get your two Telegram keys:

    1. go to  https://my.telegram.org
    2. log in with the phone number this will run as
    3. API development tools  ->  fill anything  ->  Create
    4. copy "App api_id" and "App api_hash"

  Free, takes two minutes. If the page says ERROR,
  reload it - it usually created the app anyway.

=========================================================
"""


def first_run_setup():
    """Ask for credentials and write config.json."""
    print(WELCOME)
    while True:
        api_id = input("  paste your api_id (numbers only): ").strip()
        if api_id.isdigit():
            break
        print("  that should be a number, like 1234567\n")
    while True:
        api_hash = input("  paste your api_hash (32 characters): ").strip()
        if re.fullmatch(r"[0-9a-f]{32}", api_hash, re.I):
            break
        print("  that should be 32 letters and numbers\n")

    cfg = {
        "api_id": int(api_id), "api_hash": api_hash, "session": "firstment",
        "channel": "", "reply": "U", "trigger": "",
        "timezone": DEFAULT_TZ, "active_dates": [], "active_windows": [],
        "price_range": None, "match_mode": "and", "max_claims": 1,
        "delay": True, "jitter_ms": [350, 700], "cooldown_s": 3, "dry_run": True,
        # stamped now, so a genuine first run is never asked whether to start over
        "install_id": code_fingerprint(),
    }
    with open(CFG_PATH, "w") as fh:
        json.dump(cfg, fh, indent=2)
    print("\n  saved.\n")
    return cfg


def guess_timezone():
    try:
        tz = os.readlink("/etc/localtime").split("zoneinfo/")[-1]
        tz = {"Asia/Rangoon": "Asia/Yangon", "Asia/Calcutta": "Asia/Kolkata"}.get(tz, tz)
        ZoneInfo(tz)
        return tz
    except Exception:
        return "Asia/Yangon"


DEFAULT_TZ = guess_timezone()


def _date(v):
    """Accepts 25.8.2026, 25/8/2026 or 2026-08-25. Returns 2026-08-25."""
    v = v.strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(v, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _hhmm(v):
    v = v.strip()
    try:
        h, m = v.split(":")
        return dtime(int(h), int(m))
    except Exception:
        sys.exit(f'config.json: bad time "{v}" - use 24h "HH:MM", e.g. "21:30"')


def load_config(need_channel=True):
    if not os.path.exists(CFG_PATH):
        sys.exit("no config.json - copy config.example.json to config.json and fill it in")
    with open(CFG_PATH) as fh:
        cfg = json.load(fh)
    required = ["api_id", "api_hash"] + (["channel"] if need_channel else [])
    for key in required:
        if not cfg.get(key) or str(cfg[key]).startswith("SET_"):
            sys.exit(f"config.json: {key} is not set yet")
    return cfg



CMD = "/sky"        # every command starts with this, typed into Saved Messages

HELP_MY = """SKY'S FIRST COMMENT ☁️  - သူများထက် အရင်ဦးအောင် comment ဝင်ပေးတာပါ

▸ အသုံးပြုနည်း
အောက်ကစာသားကို Saved Messages ထဲ copy ကူးပြီး ဖြည့်ပါ၊ တစ်မက်ဆေ့ခ်ျတည်း
အကုန်ပို့ပါ။ အတည်ပြုချက်မလိုဘဲ တန်းစအလုပ်လုပ်ပါတယ်။

/sky https://t.me/example
/sky word One punch man
/sky price 10000-20000
/sky day 25.8.2026
/sky time 19:00-21:30
/sky comment U
/sky max 3

ပို့လိုက်တဲ့ စာသားတစ်ခုလုံးက အသစ်လုပ်ဆောင်ချက်ပါ - အလွတ်ထားတဲ့ စာကြောင်းက
အဲ့ဒီစည်းမျဉ်းကို မသုံးဘူးလို့ ဆိုလိုပါတယ်။ အချိန်မရွေး အသစ်ပြန်ပြင်ပို့နိုင်ပါတယ်။
word / price / day / time တွေကိုပဲ ချန်ထားလို့ရပြီး /sky max နဲ့
/sky comment ကတော့ နောက်ဆုံးထားခဲ့တဲ့ တန်ဖိုးအတိုင်း ရှိနေပါမယ်။

လက်နဲ့မရိုက်ချင်ဘူးဆိုရင် /example ကို ပို့လိုက်ပါ။ နမူနာစာသားကို
တစ်ခုတည်း ပြန်ပို့ပေးပါလိမ့်မယ် - ဖိထားပြီး copy ကူး၊ ပြင်ချင်တာပြင်၊
ပြန်ပို့လိုက်ရုံပါပဲ။

▸ စာကြောင်းတစ်ကြောင်းချင်းရဲ့ အဓိပ္ပာယ်
/sky <link>
   စောင့်ကြည့်ရမယ့် channel (t.me လင့်ခ်၊ @name သို့မဟုတ် id)
/sky word
   ပို့စ်ထဲမှာ ဒီစာလုံး ပါရမယ်
/sky price
   ပို့စ်ဈေးနှုန်းက ဒီအတိုင်းအတာအတွင်း ဖြစ်ရမယ်
/sky day
   ဒီရက်တွေမှာပဲ လုပ်မယ် - 25.8.2026 သို့မဟုတ် today
/sky time
   ဒီအချိန်အတွင်းပဲ လုပ်မယ် - ၂၄ နာရီစနစ်သုံးပါ
/sky comment
   ဘာ comment ရေးမလဲ - များသောအားဖြင့် U
/sky max
   ဘယ်နှခုရရင် ရပ်မလဲ (အရေအတွက်)
/sky delay
   on = လူရေးသလိုဖြစ်အောင် နည်းနည်းစောင့်မယ် (မူရင်း)
   off = အမြန်ဆုံး ချက်ချင်းရေးမယ်

▸ ထိန်းချုပ်ရန်
/sky end       comment ရေးတာ ရပ်မယ် (ပရိုဂရမ်ကတော့ ပွင့်နေမယ်)
/sky quit      ပရိုဂရမ်ကို လုံးဝပိတ်မယ်
/sky status    လက်ရှိ သတ်မှတ်ထားတာတွေ ကြည့်မယ်
/sky why       နောက်ဆုံးပို့စ်တွေကို ဘာလို့ကျော်သွားလဲ ကြည့်မယ်
/sky channels  စောင့်ကြည့်နိုင်တဲ့ channel စာရင်း
/sky word off  စည်းမျဉ်းတစ်ခုကို ဖျက်မယ် (price / day / time လည်း တူတူပဲ)
/sky mode or   တစ်ခုခုကိုက်ရင် ရပြီ (မူရင်း: အကုန်ကိုက်မှ ရမယ်)
/sky tz        ကိုယ့်ရဲ့ အချိန်ဇုန်၊ ဥပမာ Asia/Yangon
/sky wipe      ဒီအကောင့်ကနေထွက်ပြီး အချက်အလက်အားလုံး ဖျက်မယ် (အကောင့်လဲရန်)
/start         ဒီအကူအညီစာမျက်နှာကို ပြန်ပြမယ်
/example       ကူးယူပြင်ဆင်ရန် နမူနာစာသား

▸ မစခင် သိထားရန်
channel ထဲက ပို့စ်တစ်ခုကိုဖွင့်၊ comment ကိုနှိပ်ပြီး Join ဝင်ထားပါ။ channel နဲ့
သူ့ရဲ့ comment group က သီးခြားစီ Join ရတာဖြစ်ပါတယ်။

(English: /english)"""


EXAMPLE = """/sky https://t.me/example
/sky word One punch man
/sky price 10000-20000
/sky day today
/sky time 19:00-21:30
/sky comment U
/sky max 1
/sky delay on"""


WIPE_WARN_EN = """⚠️  WIPE - this forgets the account completely.

It logs this Telegram account out, then deletes your two api keys,
the login, and every rule you have set. Nothing is kept, and there
is no undo.

To use a different account afterwards you set it up from the start:
open the app on the computer, paste the new keys from
my.telegram.org, and enter that phone number and its code.

If that is what you want, send:

/sky wipe yes"""


WIPE_DONE_EN = """🧹 Wiped.

Logged out, and the keys, the login and every rule are gone.

Open the app on the computer again and it will ask for the new
account's keys, phone number and code. This chat will not answer
any more - the new account has its own Saved Messages."""


WIPE_WARN_MY = """⚠️  အကောင့်အချက်အလက် အားလုံးကို ဖျက်မှာပါ။

ဒီ Telegram အကောင့်ကနေ ထွက်လိုက်ပြီး api key နှစ်ခု၊ login နဲ့
သတ်မှတ်ထားတဲ့ စည်းမျဉ်းအားလုံးကို ဖျက်ပစ်ပါမယ်။ ဘာမှ သိမ်းထားမှာ
မဟုတ်သလို ပြန်လည်ရယူလို့လည်း မရပါဘူး။

အကောင့်အသစ်နဲ့ ပြန်သုံးဖို့ကတော့ ကွန်ပျူတာမှာ app ကို ပြန်ဖွင့်ပြီး
my.telegram.org က key အသစ်နှစ်ခု၊ ဖုန်းနံပါတ်နဲ့ code ကို
အစကနေ ပြန်ထည့်ရပါမယ်။

သေချာပါက ဒီလိုပို့ပါ -

/sky wipe yes"""


WIPE_DONE_MY = """🧹 ဖျက်ပြီးပါပြီ။

အကောင့်ထဲကထွက်လိုက်ပြီး key၊ login နဲ့ စည်းမျဉ်းအားလုံး ပျောက်သွားပါပြီ။

ကွန်ပျူတာမှာ app ကို ပြန်ဖွင့်လိုက်ရင် အကောင့်အသစ်ရဲ့ key၊ ဖုန်းနံပါတ်နဲ့
code ကို ပြန်တောင်းပါလိမ့်မယ်။ ဒီ chat ကနေတော့ ဘာမှ ပြန်ဖြေတော့မှာ
မဟုတ်ပါဘူး - အကောင့်အသစ်မှာ သူ့ Saved Messages ကိုယ်စီ ရှိပါတယ်။"""


CHOOSE = """SKY'S FIRST COMMENT ☁️

Choose your language - type one:

   /english
   /myanmar

ဘာသာစကား ရွေးပါ - တစ်ခုကို ရိုက်ပါ"""


HELP_EN = """SKY'S FIRST COMMENT ☁️  - comment first, before anyone else can type

▸ HOW TO USE
Copy the block below into Saved Messages, fill it in, send it as ONE
message. It starts running immediately - no confirmation needed.

/sky https://t.me/example
/sky word One punch man
/sky price 10000-20000
/sky day 25.8.2026
/sky time 19:00-21:30
/sky comment U
/sky max 3

The block you send IS the whole job - a line you leave empty means
that rule is not used. Send it again any time to replace the job.
Only word / price / day / time can be left blank; /sky max and
/sky comment keep their last value.

Don't want to type it? Send  /example  and it gives you the block
on its own - hold it, copy, edit the parts you want, send it back.

▸ WHAT EACH LINE MEANS
/sky <link>   which channel to watch (t.me link, @name, or id)
/sky word     the post must contain this text
/sky price    the post's price must be in this range
/sky day      only these days      25.8.2026, or: today
/sky time     only these hours     24-hour clock
/sky comment  what to write        usually: U
/sky max      how many to claim, then it stops
/sky delay    on = wait a moment so it looks human (default)
            off = reply as fast as possible

▸ CONTROL
/sky end      stop it commenting (stays open)
/sky quit     close the program
/sky status   what it is set to now
/sky why      why the last posts were skipped
/sky channels list channels you can watch
/sky word off remove a rule (same for price / day / time)
/sky mode or  any one rule is enough (default: all must pass)
/sky tz       your timezone, e.g. Asia/Yangon
/sky lang my  switch language (en / my)
/sky wipe     forget this account - log out and set up another one
/example      a ready-made block to copy and edit
/start      show this again

(မြန်မာလို: /myanmar)

▸ BEFORE IT CAN WORK
Open a post in the channel, tap the comments, tap Join. A channel and
its comment group are two different memberships."""


class DropBot:
    def __init__(self, cfg):
        self.cfg = cfg
        self.apply_config()

        self.client = TelegramClient(
            os.path.join(HOME_DIR, cfg.get("session", "firstment")),
            int(cfg["api_id"]),
            cfg["api_hash"],
            # a fresh, un-throttled connection; no update queue backlog
            sequential_updates=False,
            auto_reconnect=True,
            connection_retries=None,     # keep retrying forever
            retry_delay=1,
            request_retries=5,
            # catch_up stays OFF on purpose: replaying the backlog of every channel
            # this account is in can take minutes on a slow link, and a claim that
            # arrives late is worthless anyway. Staying connected is what matters.
        )

        self.channel_id = None
        self.channel_name = "?"
        self.group_id = None
        self.group_peer = None          # cached InputPeer - saves a lookup per send
        self.claimed = set()            # post ids already acted on
        self.claim_count = 0
        self.session_no = 1
        self.recent = []                # last few posts judged, for /sky why
        self.in_template = False
        self.quitting = False
        self.wiping = False
        self.last_claim = 0.0

    @property
    def help_text(self):
        return HELP_MY if self.cfg.get("lang") == "my" else HELP_EN

    def apply_config(self):
        """Read self.cfg into live attributes. Re-runnable, so Telegram commands
        can change settings without a restart."""
        cfg = self.cfg
        self.reply_text = cfg.get("reply", "U")
        self.dry_run = bool(cfg.get("dry_run", True))
        self.cooldown = float(cfg.get("cooldown_s", 3))
        self.max_claims = int(cfg.get("max_claims", 1))   # 0 = unlimited
        self.delay_on = bool(cfg.get("delay", True))
        jit = cfg.get("jitter_ms", [350, 700]) if self.delay_on else [0, 0]
        self.jitter = (jit[0] / 1000.0, jit[1] / 1000.0)
        pat = cfg.get("trigger", "")
        self.trigger = re.compile(pat, re.I | re.S) if pat else None
        self.tz = ZoneInfo(cfg.get("timezone", "Asia/Yangon"))
        self.windows = []
        for w in cfg.get("active_windows", []) or []:
            a, _, b = w.partition("-")
            self.windows.append((_hhmm(a), _hhmm(b)))
        self.dates = set(cfg.get("active_dates", []) or [])
        pr = cfg.get("price_range") or None
        self.price_range = (int(pr[0]), int(pr[1])) if pr else None
        self.mode = str(cfg.get("match_mode", "and")).lower()
        if self.mode not in ("and", "or"):
            sys.exit('config.json: match_mode must be "and" or "or"')

    RULE_KEYS = ("channel", "trigger", "price_range", "active_dates",
                 "active_windows", "match_mode", "max_claims", "reply")

    def rule_snapshot(self):
        return {k: json.dumps(self.cfg.get(k)) for k in self.RULE_KEYS}

    def new_session(self):
        """A new set of rules replaces the old run outright: counters cleared,
        and it goes back to safe mode so nothing fires on rules he has not read."""
        self.session_no += 1
        self.claimed.clear()
        self.claim_count = 0
        self.cfg["dry_run"] = True
        self.apply_config()

    def save_config(self):
        with open(CFG_PATH, "w") as fh:
            json.dump(self.cfg, fh, indent=2)

    # ---------- setup ----------

    async def resolve(self):
        if not self.cfg.get("channel"):
            self.channel_id = self.group_id = self.group_peer = None
            self.channel_name = "(none yet)"
            return
        ch = await self.client.get_entity(self.cfg["channel"])
        self.channel_id = utils.get_peer_id(ch)
        self.channel_peer = await self.client.get_input_entity(ch)
        full = await self.client(functions.channels.GetFullChannelRequest(channel=ch))
        linked = getattr(full.full_chat, "linked_chat_id", None)
        if not linked:
            raise ValueError(f"'{utils.get_display_name(ch)}' has no comment thread. "
                             "Only channels with comments enabled can be used.")
        group = next(c for c in full.chats if c.id == linked)
        self.group_id = utils.get_peer_id(group)
        # resolve ONCE at startup so the hot path never does a peer lookup
        self.group_peer = await self.client.get_input_entity(self.group_id)
        self.channel_name = utils.get_display_name(ch)
        log(f"channel : {self.channel_name}  ({self.channel_id})")
        log(f"thread  : {utils.get_display_name(group)}  ({self.group_id})")

        if await self.is_member():
            log("membership: joined the discussion group - ok")
        else:
            log("membership: NOT a member of the discussion group.")
            log("            Open any post's comments and tap Join, or you cannot post.")

        gfull = await self.client(functions.channels.GetFullChannelRequest(channel=group))
        slow = getattr(gfull.full_chat, "slowmode_seconds", None)
        if slow:
            log(f"SLOW MODE: {slow}s between messages in that group.")
            log("           Telegram itself will reject a second comment inside that window.")
        else:
            log("slow mode: off")

    # ---------- hot path ----------

    def in_window(self, when):
        """when: the post's timestamp (UTC). Judged in the configured timezone."""
        local = (when or datetime.now(timezone.utc)).astimezone(self.tz)
        if self.dates and local.strftime("%Y-%m-%d") not in self.dates:
            return False
        if not self.windows:
            return True                      # dates given, any time of day
        t = local.time()
        for a, b in self.windows:
            if a <= b:
                if a <= t <= b:
                    return True
            elif t >= a or t <= b:           # window crosses midnight
                return True
        return False

    def explain(self, text, when=None):
        """Per-rule verdict, for the log and for /sky why."""
        bits = []
        if self.trigger:
            bits.append(("word", self.trigger.search(text or "") is not None, ""))
        if self.price_range:
            found = prices_in(text)
            lo, hi = self.price_range
            ok = any(lo <= v <= hi for v in found)
            bits.append(("price", ok, f"found {found}" if found else "no price found"))
        if self.windows or self.dates:
            bits.append(("time", self.in_window(when), ""))
        return bits

    def matches(self, text, when=None):
        """A rule only counts if it is configured. With both set, match_mode
        decides: "and" = keyword AND time (narrow), "or" = either one."""
        kw = self.trigger.search(text or "") is not None if self.trigger else None
        win = self.in_window(when) if (self.windows or self.dates) else None
        price = None
        if self.price_range:
            lo, hi = self.price_range
            price = any(lo <= v <= hi for v in prices_in(text))
        checks = [c for c in (kw, win, price) if c is not None]
        if not checks:
            return True                      # nothing configured: everything fires
        return all(checks) if self.mode == "and" else any(checks)

    def rule_description(self):
        kw = f"text matches /{self.cfg['trigger']}/" if self.trigger else None
        bits = []
        if self.dates:
            bits.append("on " + ", ".join(sorted(self.dates)))
        if self.windows:
            bits.append("between " + " or ".join(
                f"{a.strftime('%H:%M')}-{b.strftime('%H:%M')}" for a, b in self.windows))
        tm = (" ".join(bits) + f" ({self.tz})") if bits else None
        pr = (f"price between {self.price_range[0]:,} and {self.price_range[1]:,} ks"
              if self.price_range else None)
        parts = [p for p in (kw, pr, tm) if p]
        if not parts:
            return "EVERY new post (no keyword, no time limit)"
        return f" {self.mode.upper()} ".join(parts)

    def judge(self, post_id, text, when):
        """Decide, log the reasoning, and keep it for /sky why."""
        ok = self.matches(text, when)
        bits = self.explain(text, when)
        detail = "  ".join(f"{n}={'yes' if v else 'NO'}{(' ' + x) if x else ''}"
                           for n, v, x in bits) or "no rules"
        preview = (text or "<no text>").replace("\n", " / ")[:60]
        log(f"post {post_id}: {'MATCH' if ok else 'skip'}  {detail}  |  {preview}")
        self.recent.insert(0, f"post {post_id}: {'MATCH' if ok else 'skip'}\n"
                              f"  {detail}\n  {preview}")
        del self.recent[6:]
        return ok

    async def claim(self, post_id, reply_to_id, route):
        # single-threaded loop: this check-and-add is atomic (no await between)
        if post_id in self.claimed:
            return
        if self.max_claims and self.claim_count >= self.max_claims:
            log(f"post {post_id}: MATCHED but budget spent "
                f"({self.claim_count}/{self.max_claims}) - not claiming")
            return
        now = time.monotonic()
        if now - self.last_claim < self.cooldown:
            log(f"post {post_id}: skipped (cooldown)")
            return
        self.claimed.add(post_id)
        self.last_claim = now

        if self.jitter[1] > 0:
            await asyncio.sleep(random.uniform(*self.jitter))

        t0 = time.perf_counter()
        if self.dry_run:
            self.claim_count += 1        # count it, so dry-run honours the budget too
            log(f"[dry-run] would reply {self.reply_text!r} to msg {reply_to_id} "
                f"(post {post_id}, via {route}) [{self.claim_count}/{self.max_claims or '∞'}]")
            if self.max_claims and self.claim_count >= self.max_claims:
                log("budget spent - it would stop claiming here")
            return
        try:
            await self.client(functions.messages.SendMessageRequest(
                peer=self.group_peer,
                message=self.reply_text,
                random_id=random.randrange(-(2 ** 63), 2 ** 63),
                no_webpage=True,
                reply_to=types.InputReplyToMessage(reply_to_msg_id=reply_to_id),
            ))
            self.claim_count += 1
            took = (time.perf_counter() - t0) * 1000
            log(f"SENT {self.reply_text!r} -> post {post_id} via {route} "
                f"in {took:.0f} ms [{self.claim_count}/{self.max_claims or '∞'}]")
            await self.notify(f"commented {self.reply_text!r} on a post in "
                              f"{self.channel_name}  ({took:.0f} ms) "
                              f"[{self.claim_count}/{self.max_claims or '∞'}]")
            if self.max_claims and self.claim_count >= self.max_claims:
                await self.finish(f"claimed {self.claim_count} of {self.max_claims}")
        except Exception as exc:
            self.claimed.discard(post_id)
            log(f"send failed for post {post_id}: {type(exc).__name__}: {exc}")


    # ---------- control from Saved Messages ----------

    def status_text(self):
        used = f"{self.claim_count}/{self.max_claims or '∞'}"
        return "\n".join([
            f"{'🟢 ARMED - it will reply' if not self.dry_run else '⚪️ SAFE MODE - logs only'}",
            f"channel : {self.channel_name}",
            f"fires on: {self.rule_description()}",
            f"reply   : {self.reply_text!r}",
            f"claimed : {used} this run  (session {self.session_no})",
            (f"delay   : human, {self.cfg.get('jitter_ms', [350, 700])[0]}-"
             f"{self.cfg.get('jitter_ms', [350, 700])[1]} ms before replying"
             if self.delay_on else
             "delay   : OFF - instant. fastest, but obvious to the seller"),
            f"version : {__version__}",
        ])

    async def notify(self, text):
        """Report to Saved Messages - the only screen he has when it runs on a server."""
        try:
            await self.client.send_message("me", text)
        except Exception as exc:
            log(f"could not write to Saved Messages: {exc}")

    async def finish(self, why):
        """Budget spent: stop claiming, say so, but stay running so he can
        re-arm from his phone. Exiting would leave him with no way back in."""
        self.cfg["dry_run"] = True
        self.apply_config()
        self.save_config()
        log(f"STOPPED: {why} - back to safe mode, still listening for commands")
        await self.notify(f"✅ done - {why}\n\n{self.status_text()}\n\n"
                          "to go again: send  /sky on\n"
                          "to let it claim more next time, raise the limit first, "
                          "e.g.  /sky max 5")

    async def arm(self):
        """Turn it on if that is safe. Returns "" on success, else the reason."""
        if not self.group_peer:
            return "no channel chosen yet - send the channel link first"
        if not await self.is_member():
            return ("this account has not joined the comment group.\n"
                    "open a post in the channel, tap the comments, tap Join")
        if not (self.trigger or self.windows or self.dates or self.price_range):
            return "no rules set - it would answer every post"
        self.cfg["dry_run"] = False
        self.apply_config()
        return ""

    async def is_member(self):
        if not self.group_peer:
            return False
        try:
            await self.client(functions.channels.GetParticipantRequest(
                channel=self.group_peer, participant="me"))
            return True
        except Exception:
            return False

    @staticmethod
    def looks_like_channel(arg):
        """Bare targets: t.me links, @names, numeric ids."""
        a = arg.strip()
        return bool(re.match(r"^(https?://)?t\.me/", a, re.I) or
                    re.fullmatch(r"@[\w_]{4,}", a) or
                    re.fullmatch(r"-?\d{6,}", a))

    @staticmethod
    def channel_target(arg):
        """t.me link / @name / id  ->  something get_entity understands."""
        a = arg.strip().rstrip("/")
        a = re.sub(r"^(https?://)?t\.me/", "", a, flags=re.I)
        if a.startswith("+") or a.lower().startswith("joinchat/"):
            return None                       # private invite - must join in the app
        if re.fullmatch(r"-?\d+", a):
            return int(a)
        return a if a.startswith("@") else "@" + a

    async def switch_channel(self, arg):
        target = self.channel_target(arg)
        if target is None:
            return ("that is a private invite link. open it in Telegram and join first,\n"
                    "then send  /sky channels  and pick it from the list.")
        previous = self.cfg.get("channel")
        self.cfg["channel"] = target
        try:
            await self.resolve()
        except Exception as exc:
            self.cfg["channel"] = previous
            try:
                await self.resolve()
            except Exception:
                pass
            return f"could not switch: {exc}\nstill watching {self.channel_name}"
        self.apply_config()                   # session reset happens in handle_message
        note = "" if await self.is_member() else (
            "\n⚠️ not joined to this channel's comment group yet - "
            "open a post, tap the comments, tap Join")
        return f"watching: {self.channel_name}   (safe mode on){note}"

    async def apply_one(self, cmd, arg):
        """One command. Returns a short line. Does not print full status."""
        cfg = self.cfg

        if cmd in ("help", ""):
            return self.help_text
        if cmd == "status":
            return ""                       # status is appended by the caller anyway

        if cmd == "why":
            if not self.recent:
                return "no posts seen yet in " + self.channel_name
            return "last posts judged:\n\n" + "\n\n".join(self.recent)

        if cmd == "channels":
            rows = []
            async for d in self.client.iter_dialogs():
                e = d.entity
                if not isinstance(e, types.Channel) or not e.broadcast:
                    continue
                mark = "  <- current" if utils.get_peer_id(e) == self.channel_id else ""
                rows.append(f"{utils.get_peer_id(e)}  {utils.get_display_name(e)}{mark}")
                if len(rows) >= 25:
                    break
            return "pick one with  /sky <id>\n\n" + "\n".join(rows)

        if cmd == "channel":
            if not arg:
                return f"watching: {self.channel_name}"
            return await self.switch_channel(arg)

        if cmd == "on":
            why = await self.arm()
            return "armed" if not why else "NOT ARMED - " + why
        if cmd in ("off", "end", "stop"):
            cfg["dry_run"] = True
            return ("⏹ stopped - it will not comment on anything.\n"
                    "still listening, so /sky on starts it again.\n"
                    "to close the program completely: /sky quit")

        # Two steps on purpose. One stray word in Saved Messages should not be
        # able to log him out of Telegram.
        if cmd in ("wipe", "logout", "signout"):
            if arg.lower() not in ("yes", "y", "ok", "confirm", "sure"):
                return WIPE_WARN_MY if self.cfg.get("lang") == "my" else WIPE_WARN_EN
            cfg["dry_run"] = True
            self.wiping = True
            return WIPE_DONE_MY if self.cfg.get("lang") == "my" else WIPE_DONE_EN

        if cmd in ("quit", "exit", "close"):
            cfg["dry_run"] = True
            self.quitting = True
            return ("👋 closing. open the app again when you need it.\n"
                    "(settings are kept)")

        # ---- rules -------------------------------------------------------
        # In a pasted template a blank line means "I don't want this rule".
        # A one-line command with no value is treated as a typo and left alone.
        if not arg:
            if self.in_template and cmd in ("word", "price", "day", "time"):
                arg = "off"
            else:
                return ""
        off = arg.lower() == "off"

        if cmd == "word":
            if off:
                cfg["trigger"] = ""
                return "word rule removed"
            try:
                re.compile(arg, re.I | re.S)
            except re.error as e:
                return f"word: bad pattern ({e})"
            cfg["trigger"] = arg
            return f"word = {arg}"

        if cmd == "price":
            if off:
                cfg["price_range"] = None
                return "price rule removed"
            m = re.fullmatch(r"\s*(\d[\d,]*)\s*-\s*(\d[\d,]*)\s*", arg)
            if not m:
                return "price: use a range like  10000-20000"
            lo, hi = (int(g.replace(",", "")) for g in m.groups())
            if lo > hi:
                lo, hi = hi, lo
            cfg["price_range"] = [lo, hi]
            return f"price = {lo:,}-{hi:,} ks"

        if cmd == "day":
            if off:
                cfg["active_dates"] = []
                return "day rule removed"
            if arg.lower() == "today":
                cfg["active_dates"] = [datetime.now(self.tz).strftime("%Y-%m-%d")]
                return f"day = {cfg['active_dates'][0]}"
            days = []
            for d in arg.split(","):
                iso = _date(d)
                if not iso:
                    return f"day: '{d.strip()}' is not a date. use 25.8.2026"
                days.append(iso)
            cfg["active_dates"] = days
            return "day = " + ", ".join(days)

        if cmd == "time":
            if off:
                cfg["active_windows"] = []
                return "time rule removed"
            wins = [w.strip() for w in arg.split(",") if w.strip()]
            for w in wins:
                a, sep, b = w.partition("-")
                if not sep:
                    return f"time: '{w}' needs a dash, e.g. 19:00-21:30"
                for part in (a, b):
                    try:
                        h, mi = part.strip().split(":")
                        dtime(int(h), int(mi))
                    except Exception:
                        return f"time: '{part.strip()}' is not a 24h time, e.g. 21:30"
            cfg["active_windows"] = wins
            return "time = " + ", ".join(wins)

        if cmd == "example":
            return EXAMPLE, False

        if cmd == "lang":
            a = arg.lower()
            if a in ("my", "mm", "myanmar", "burmese"):
                cfg["lang"] = "my"
                return HELP_MY
            if a in ("en", "eng", "english"):
                cfg["lang"] = "en"
                return HELP_EN
            return "lang: en / my"

        if cmd == "tz":
            if not arg:
                return f"timezone is {cfg.get('timezone', 'Asia/Yangon')}"
            try:
                ZoneInfo(arg)
            except Exception:
                return (f"'{arg}' is not a timezone. use names like "
                        "Asia/Yangon, Asia/Bangkok, Europe/London")
            cfg["timezone"] = arg
            return f"timezone = {arg}"

        if cmd == "delay":
            a = arg.lower()
            if a in ("on", "yes", "human"):
                cfg["delay"] = True
                lo, hi = cfg.get("jitter_ms", [350, 700])
                return f"delay on - waits {lo}-{hi} ms, looks human"
            if a in ("off", "no"):
                cfg["delay"] = False
                return "delay OFF - replies as fast as it can"
            return "delay: on / off"

        if cmd == "mode":
            if arg.lower() not in ("and", "or"):
                return "mode: and / or"
            cfg["match_mode"] = arg.lower()
            return f"mode = {arg.lower()}"

        if cmd == "max":
            if not arg.isdigit():
                return "max: give a number, e.g. 3   (0 = unlimited, careful)"
            cfg["max_claims"] = int(arg)
            return f"max = {arg}"

        if cmd in ("comment", "reply"):
            cfg["reply"] = arg
            return f"comment = {arg!r}"

        return f"don't know '{cmd}'"

    async def handle_message(self, text):
        """A whole Saved Messages message - one command or a filled-in template."""
        lines = [l.strip() for l in text.splitlines() if l.strip().lower().startswith(CMD)]
        self.in_template = len(lines) > 1     # a pasted block, not a single tweak
        before = self.rule_snapshot()
        results = []
        for line in lines:
            rest = line[len(CMD):].strip()
            if not rest:
                continue
            if self.looks_like_channel(rest):          # "/sky https://t.me/example"
                results.append(await self.switch_channel(rest))
                continue
            parts = rest.split(maxsplit=1)
            cmd = parts[0].lower()
            arg = parts[1].strip() if len(parts) > 1 else ""
            out = await self.apply_one(cmd, arg)
            if out:
                results.append(out)
        if self.wiping:
            # nothing else matters now, and save_config() below would only put
            # config.json back a second after do_wipe() deletes it
            return "\n".join(r for r in results if isinstance(r, str) and r)
        if any(r in (HELP_EN, HELP_MY) for r in results):
            return self.help_text
        self.apply_config()
        after = self.rule_snapshot()
        changed = {k for k in self.RULE_KEYS if before[k] != after[k]}
        if changed:
            was = self.claim_count
            self.new_session()
            note = (f"▶ new session {self.session_no}"
                    + (f" - previous run ended after {was} claim(s)" if was else ""))
            # Setting rules arms it. Changing only the channel does not - rules written
            # for a different shop must not go live on a new one by accident.
            if changed - {"channel"}:
                why = await self.arm()
                note += "\n" + ("▶ running" if not self.dry_run else "NOT ARMED - " + why)
            else:
                note += "\ncheck the rules below, then  /sky on"
            results.append(note)
        self.save_config()
        body = "\n".join(results)
        return (body + "\n\n" if body else "") + self.status_text()

    def install(self):
        # One router instead of per-chat filters: the target can be switched from
        # Telegram at runtime, and re-registering handlers mid-flight is fragile.
        @self.client.on(events.NewMessage())
        async def router(event):
            cid = event.chat_id
            if cid == self.group_id:
                await self.on_mirror(event)
            elif cid == self.channel_id:
                await self.on_post(event)

        @self.client.on(events.NewMessage(chats="me", outgoing=True))
        async def on_command(event):
            txt = (event.raw_text or "").strip()
            low = txt.lower()
            if low in ("/english", "/en"):
                self.cfg["lang"] = "en"
                self.save_config()
                await event.reply(HELP_EN)
                return
            if low in ("/myanmar", "/mm", "/burmese"):
                self.cfg["lang"] = "my"
                self.save_config()
                await event.reply(HELP_MY)
                return
            if low in ("/example", "/eg"):
                await event.reply(EXAMPLE)   # nothing else, so it copies clean
                return
            if low in ("/start", "/help", "start", "help"):
                # first time: ask which language. after that, go straight to the guide.
                await event.reply(self.help_text if self.cfg.get("lang") else CHOOSE)
                return
            if not txt.lower().startswith(CMD):
                return                      # ordinary note to self - ignore
            try:
                out = await self.handle_message(txt)
            except Exception as exc:
                out = f"that failed: {type(exc).__name__}: {exc}"
            await event.reply(out)
            if self.wiping:
                await self.do_wipe()
                return
            if self.quitting:
                log("quit requested from Saved Messages - shutting down")
                await self.client.disconnect()

    async def do_wipe(self):
        """Delete the files FIRST, then log out.

        🔴 The order is the whole point, and 1.3 had it backwards. log_out()
        disconnects; that ends run_until_disconnected(), start() returns, and the
        event loop is torn down - which cancels THIS task while it is still
        suspended inside the log_out() await. Anything written after that await
        never runs. In 1.3 the login was deleted but config.json survived, so the
        next launch skipped the api keys and went straight to asking for a phone
        number. Deleting before the await cannot be cancelled, so it always happens.

        log_out() still matters: it ends the session at Telegram's end, which
        deleting a file cannot do."""
        log("wipe requested from Saved Messages")
        removed = wipe_files(self.cfg)
        log("wiped: " + (", ".join(removed) if removed else "nothing was left to remove"))

        # The auth key is already in memory, so logging out does not need the file
        # we just deleted.
        try:
            await self.client.log_out()
            log("logged out - Telegram no longer lists this session")
        except Exception as exc:
            log(f"log out failed ({type(exc).__name__}: {exc})")
            log("the keys and the login are gone from this computer, but Telegram")
            log("may still list the session - end it under Settings > Devices")
            try:
                if self.client.is_connected():
                    await self.client.disconnect()
            except Exception:
                pass
        # A sync sweep, so it runs even if the loop is closing: sqlite can drop a
        # fresh -journal beside the session it just closed.
        wipe_files(self.cfg)
        log("open it again and it will ask for the new account's keys.")

    # FAST PATH. Telegram mirrors every channel post into the linked group, and that
    # mirrored message IS the root of the comment thread - so we already know what to
    # reply to. Zero extra round trips.
    async def on_mirror(self, event):
        m = event.message
        fwd = m.fwd_from
        if not fwd or fwd.channel_post is None:
            return
        if fwd.from_id is not None and utils.get_peer_id(fwd.from_id) != self.channel_id:
            return
        if not self.judge(fwd.channel_post, m.raw_text, m.date):
            return
        await self.claim(fwd.channel_post, m.id, "mirror")

    # BACKUP PATH. If the channel update lands first, ask Telegram for the thread root.
    # Costs one extra round trip, hence second.
    async def on_post(self, event):
        m = event.message
        if not self.judge(m.id, m.raw_text, m.date):
            return
        if m.id in self.claimed:
            return
        try:
            res = await self.client(functions.messages.GetDiscussionMessageRequest(
                peer=self.channel_peer, msg_id=m.id))
            root = res.messages[0].id
        except Exception as exc:
            log(f"post {m.id}: no thread yet ({type(exc).__name__})")
            return
        await self.claim(m.id, root, "channel")

    async def keepalive(self):
        # keeps the socket hot so the first send after a quiet hour is not the
        # one that pays for a reconnect
        while True:
            await asyncio.sleep(120)
            try:
                await self.client(functions.updates.GetStateRequest())
            except Exception:
                pass

    async def run(self):
        if not self.client.is_connected():
            await self.client.connect()
        me = await self.client.get_me()
        log(f"version : {__version__}")
        log(f"account : {utils.get_display_name(me)} (@{me.username})")
        try:
            await self.resolve()
        except ValueError as exc:
            log(str(exc))
        self.install()
        log(f"fires on: {self.rule_description()}")
        shown = ("%d-%d ms" % tuple(self.cfg.get("jitter_ms", [350, 700]))
                 if self.delay_on else "OFF (instant)")
        log(f"reply   : {self.reply_text!r}   delay {shown}   cooldown {self.cooldown}s")
        log(f"budget  : {self.max_claims or 'UNLIMITED - it will answer every matching post'}")
        log("MODE    : DRY RUN - nothing will be sent" if self.dry_run else "MODE    : LIVE")
        if not self.channel_id:
            log("no channel chosen yet.")
            log("open Telegram > Saved Messages and send:  /start")
        log("running. control it from Saved Messages - send:  /start")
        asyncio.ensure_future(self.keepalive())
        await self.client.run_until_disconnected()


async def do_login(cfg):
    client = TelegramClient(os.path.join(HERE, cfg.get("session", "firstment")),
                            int(cfg["api_id"]), cfg["api_hash"])
    await client.start()
    me = await client.get_me()
    print(f"logged in as {utils.get_display_name(me)} (@{me.username})")
    dc = client.session.dc_id
    where = {1: "Miami", 2: "Amsterdam", 3: "Miami", 4: "Amsterdam", 5: "Singapore"}
    print(f"account datacenter: DC{dc} ({where.get(dc, '?')}) - host the bot there")
    print("session file written. you can copy it to your server.")
    await client.disconnect()


async def do_list(cfg):
    """Print the channels this account can see, so we can identify a private one."""
    bot = DropBot(cfg)
    await bot.client.connect()
    if not await bot.client.is_user_authorized():
        sys.exit("not logged in - run:  python dropbot.py --login")
    print(f"{'id':>15}  {'thread?':7}  name")
    async for d in bot.client.iter_dialogs():
        e = d.entity
        if not isinstance(e, types.Channel) or not e.broadcast:
            continue
        try:
            full = await bot.client(functions.channels.GetFullChannelRequest(channel=e))
            linked = "yes" if getattr(full.full_chat, "linked_chat_id", None) else "-"
        except Exception:
            linked = "?"
        uname = f"  @{e.username}" if e.username else ""
        print(f"{utils.get_peer_id(e):>15}  {linked:7}  {utils.get_display_name(e)}{uname}")
        await asyncio.sleep(0.4)   # stay under Telegram's rate limit
    await bot.client.disconnect()


async def do_watch(cfg):
    """Log every post and every thread mirror. Claims nothing. Use this to learn
    what a real drop looks like before writing the trigger."""
    bot = DropBot(cfg)
    await bot.client.connect()
    if not await bot.client.is_user_authorized():
        sys.exit("not logged in - run:  python dropbot.py --login")
    await bot.resolve()
    seen = {}

    def preview(t):
        t = (t or "<no text>").replace("\n", " / ")
        return t[:140] + ("..." if len(t) > 140 else "")

    @bot.client.on(events.NewMessage(chats=bot.group_id))
    async def _mirror(event):
        fwd = event.message.fwd_from
        if not fwd or fwd.channel_post is None:
            return
        pid = fwd.channel_post
        first = pid not in seen
        seen.setdefault(pid, time.perf_counter())
        delta = "" if first else f"  (+{(time.perf_counter()-seen[pid])*1000:.0f} ms after channel)"
        log(f"post {pid} | MIRROR{delta} | matches={bot.matches(event.message.raw_text, event.message.date)}")
        if first:
            log(f"    {preview(event.message.raw_text)}")

    @bot.client.on(events.NewMessage(chats=bot.channel_id))
    async def _post(event):
        pid = event.message.id
        first = pid not in seen
        seen.setdefault(pid, time.perf_counter())
        delta = "" if first else f"  (+{(time.perf_counter()-seen[pid])*1000:.0f} ms after mirror)"
        log(f"post {pid} | CHANNEL{delta} | matches={bot.matches(event.message.raw_text, event.message.date)}")
        if first:
            log(f"    {preview(event.message.raw_text)}")

    log(f"rule being tested: {bot.rule_description()}")
    log("WATCH ONLY - nothing will ever be sent. ctrl-c to stop.")
    await bot.client.run_until_disconnected()


async def do_check(cfg):
    bot = DropBot(cfg)
    await bot.client.connect()
    if not await bot.client.is_user_authorized():
        sys.exit("not logged in - run:  python dropbot.py --login")
    dc = bot.client.session.dc_id
    where = {1: "Miami", 2: "Amsterdam", 3: "Miami", 4: "Amsterdam", 5: "Singapore"}
    log(f"datacenter: DC{dc} ({where.get(dc, '?')}) - a VPS belongs in that city")
    await bot.resolve()
    for _ in range(2):                      # warm up; ignore connection setup
        await bot.client(functions.updates.GetStateRequest())
    samples = []
    for _ in range(8):
        t0 = time.perf_counter()
        await bot.client(functions.updates.GetStateRequest())
        samples.append((time.perf_counter() - t0) * 1000)
    samples.sort()
    log(f"round-trip: best {samples[0]:.0f} ms | median {samples[len(samples)//2]:.0f} ms "
        f"| worst {samples[-1]:.0f} ms")
    log("under ~30 ms = properly hosted. over ~150 ms = you lose to anyone who is.")
    await bot.client.disconnect()


def main():
    ap = argparse.ArgumentParser(
        prog="firstment",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="""
firstment - comment first, before anyone else can type.

Watches a Telegram channel and comments on a post the moment it appears,
in that post's comment thread. It signs in as YOUR account, so the comment
comes from you - it is not a bot user.

WHAT IT CAN DO
  - match posts by text, price range, day and time of day
  - stop automatically after N claims, so you don't buy the whole sale
  - wait a random moment first, so the timing looks human
  - be controlled entirely from Telegram Saved Messages, from your phone,
    with no access to this computer

GETTING STARTED
  1. run it. it asks for two keys from https://my.telegram.org
  2. it asks for your phone number and the code Telegram sends you
  3. open Telegram > Saved Messages and send  /start

Everything after that happens in Saved Messages. Send /start there for
the list of commands.""",
        epilog="""examples:
  firstment               run it (and set it up the first time)
  firstment --check         test the connection, show your latency
  firstment --list          list the channels this account is in
  firstment --watch         log what posts arrive, never comment
  firstment --wipe          log out, then forget this account completely
  firstment --reset         delete the files only - cannot log out
""")
    ap.add_argument("--version", action="version", version=f"firstment {__version__}")
    ap.add_argument("--check", action="store_true", help="test the connection and settings")
    ap.add_argument("--list", action="store_true", help="list channels this account is in")
    ap.add_argument("--watch", action="store_true", help="log posts, never comment")
    ap.add_argument("--wipe", action="store_true",
                    help="log out properly, then forget the keys and the settings")
    ap.add_argument("--reset", action="store_true",
                    help="delete the settings and the login file (cannot log out)")
    ap.add_argument("--config", metavar="PATH", help="use a different settings file")
    args = ap.parse_args()

    if args.config:
        global CFG_PATH
        CFG_PATH = os.path.abspath(args.config)

    if args.wipe:
        if not os.path.exists(CFG_PATH):
            print("nothing set up here - nothing to wipe.")
            return
        cfg = load_config(need_channel=False)

        async def _go():
            await full_wipe(DropBot(cfg).client, cfg)

        asyncio.run(_go())
        print("run it again to set up another account.")
        return

    if args.reset:
        removed = wipe_files()
        for name in removed:
            print("removed", name)
        print("run it again to start over." if removed else "nothing to remove.")
        print("note: the login file is gone, but Telegram still lists the session.")
        print("      /sky wipe from Saved Messages logs out properly.")
        return

    had_config = os.path.exists(CFG_PATH)
    cfg = load_config(need_channel=False) if had_config else first_run_setup()

    if args.list:
        asyncio.run(do_list(cfg))
    elif args.watch:
        try:
            asyncio.run(do_watch(cfg))
        except KeyboardInterrupt:
            print()
    elif args.check:
        asyncio.run(do_check(cfg))
    else:
        try:
            asyncio.run(start(cfg, had_config))
        except KeyboardInterrupt:
            print("\nstopped.")


async def full_wipe(client, cfg):
    """Log out and delete everything. Same order as /sky wipe, same reason:
    the files go first, because the logout can take the process down with it."""
    removed = wipe_files(cfg)
    log("wiped: " + (", ".join(removed) if removed else "nothing was left to remove"))
    try:
        if client is not None:
            if not client.is_connected():
                await client.connect()
            if await client.is_user_authorized():
                await client.log_out()
                log("logged out - Telegram no longer lists this session")
            else:
                await client.disconnect()
    except Exception as exc:
        log(f"could not log out ({type(exc).__name__}: {exc})")
        log("end the session yourself in Telegram > Settings > Devices")
    return removed


async def offer_fresh_start(bot, cfg, had_config):
    """Old data, new copy of the program: say so, and make starting over one word.

    Only asked when the copy actually changed - an update or a re-install, which
    look the same from in here. Never on a plain re-launch, and never when there is
    nobody at the keyboard to answer."""
    if not had_config or not sys.stdin.isatty():
        return False
    now = code_fingerprint()
    if not now or cfg.get("install_id") == now:
        return False

    try:
        authorized = await bot.client.is_user_authorized()
    except Exception:
        authorized = False
    if authorized:
        try:
            me = await bot.client.get_me()
            who = utils.get_display_name(me) + (f" (@{me.username})" if me.username else "")
        except Exception:
            who = "someone - could not reach Telegram to check"
    else:
        who = "nobody - but the api keys from before are still here"

    print(f"""
=========================================================
  OLD DATA FOUND ON THIS COMPUTER

  This is a different copy of the program than the one
  that ran last time. That is either an update or a
  fresh install - from in here they look the same, so
  it is asking instead of guessing.

    logged in as : {who}
    watching     : {cfg.get('channel') or '(nothing yet)'}

    [o]  old  - carry on with this account
    [n]  new  - log out, forget it all, set up another

=========================================================
""")
    while True:
        answer = input("  o or n:  ").strip().lower()
        if answer in ("o", "old", ""):
            cfg["install_id"] = now              # asked and answered; don't ask again
            with open(CFG_PATH, "w") as fh:
                json.dump(cfg, fh, indent=2)
            print("  keeping it.\n")
            return False
        if answer in ("n", "new"):
            break
        print("  type  o  to keep it, or  n  to start over.")

    print()
    await full_wipe(bot.client, cfg)
    print("\n  Gone. Setting up the new account now.\n")
    return True


async def start(cfg, had_config=True):
    """Log in if needed, then run until stopped.

    The loop is for one case: starting over throws away the api keys this client
    was built with, so a whole new client has to be built around the new ones."""
    while True:
        bot = await _connect(cfg)
        if not await offer_fresh_start(bot, cfg, had_config):
            break
        cfg = first_run_setup()
        had_config = False

    if not await bot.client.is_user_authorized():
        print("\n  Now log in to Telegram.")
        print("  Enter your phone number with the country code, like +959123456789")
        print("  Telegram will send a code to the app on your phone.\n")
        await bot.client.disconnect()
        await bot.client.start()
        me = await bot.client.get_me()
        dc = bot.client.session.dc_id
        where = {1: "Miami", 2: "Amsterdam", 3: "Miami", 4: "Amsterdam", 5: "Singapore"}
        print(f"\n  logged in as {utils.get_display_name(me)}")
        print(f"  your Telegram datacenter is DC{dc} ({where.get(dc, '?')})")
        print("  if you ever rent a server for this, rent it in that city.\n")
        print("  Next: open Telegram, go to Saved Messages, send  /start\n")

    await bot.run()


async def _connect(cfg):
    bot = DropBot(cfg)
    try:
        await bot.client.connect()
    except Exception as exc:
        if "database is locked" in str(exc):
            sys.exit("Sky's first comment is already running somewhere else.\n\n"
                     "To close it: send  /sky quit  in Saved Messages,\n"
                     "or quit the Terminal window it is running in.\n\n"
                     "(/sky end only stops it commenting - it keeps running so you\n"
                     " can start it again from your phone.)")
        raise
    return bot


if __name__ == "__main__":
    main()
