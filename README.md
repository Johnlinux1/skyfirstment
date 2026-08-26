<h1 align="center">Sky's first comment ☁️</h1>
<p align="center">Comment first, before anyone else can type.</p>
<p align="center"><sub>by Sky — a medical student who loves code 😎</sub></p>

---

Some Telegram shops sell by dropping a post and letting the first commenter take it.
It watches for those posts and comments for you — matched on text, price, day
and time — then stops after however many you asked for.

It signs in as **your own account**, so the comment comes from you. It is not a bot user
and nothing appears next to your name.

Once it's running you never touch the computer again. Everything is controlled from
**Telegram Saved Messages**, from your phone, in English or Burmese.

## How to use it

**1. Download.** Open the [Releases](../../releases/latest) tab and download
`SkysFirstComment-mac.zip`. Unzip it.

**2. Open it.** Double-click the app. macOS will refuse the first time — it is not
signed with a paid Apple certificate. Go to **System Settings → Privacy & Security**,
scroll to the bottom, and click **Open Anyway**. It opens normally after that.

**3. Get your two Telegram keys.** A Terminal window opens and asks for them. Go to
[my.telegram.org](https://my.telegram.org), log in with the phone number this will run
as, click *API development tools*, type anything into the form, and click Create. Copy
the `api_id` and `api_hash` and paste them in. Free, two minutes.

**4. Log in.** It asks for your phone number and the code Telegram sends to your app.

**5. Open Telegram → Saved Messages** — your own notes to yourself — and send `/start`.
Choose English or Burmese. Everything after this happens there, from your phone.

**6. Join the channel's comments.** Open any post in the channel you want to watch, tap
the comments, tap **Join**. A channel and its comment group are two separate
memberships. It will refuse to start without this.

**7. Send `/example`.** It hands you a block. Copy it, change the parts you want, send
it back as one message. It starts working straight away.

## Install

**macOS** — download `SkysFirstComment-mac.zip` from
[Releases](../../releases/latest), unzip, double-click.

> macOS will refuse the first time — the app isn't signed with a paid Apple certificate.
> Go to **System Settings → Privacy & Security**, scroll down, click **Open Anyway**.
> Or run `xattr -dr com.apple.quarantine "Sky's first comment.app"` once.
>
> If you received the app through Telegram or Messages rather than a browser, the
> **Open Anyway** button will not appear — files written by sandboxed apps are blocked
> outright. Use the `xattr` command, or download it from Releases instead.

**Linux / server** — `bash start.sh`

**Anything else** — `pip install telethon && python firstment.py`

## Setup

It asks for two keys from [my.telegram.org](https://my.telegram.org) — log in with the
phone number this will run as, open *API development tools*, fill anything into the form,
click Create, copy the `api_id` and `api_hash`. Free, two minutes.

Then your phone number and the code Telegram sends you.

Then open Telegram → **Saved Messages** → send `/start`.

## Use

Send `/example` and it hands you a block to copy, edit and send back:

```
/sky https://t.me/example
/sky word One punch man
/sky price 10000-20000
/sky day today
/sky time 19:00-21:30
/sky comment U
/sky max 1
/sky delay on
```

Send it as one message and it starts running. A line you leave blank is a rule you don't
want. Send a new block any time to replace the job.

| | |
|---|---|
| `/sky <link>` | which channel to watch |
| `/sky word` | the post must contain this |
| `/sky price` | the post's price must be in this range |
| `/sky day` | only these days — `25.8.2026`, or `today` |
| `/sky time` | only these hours, 24-hour clock |
| `/sky comment` | what to write |
| `/sky max` | how many to claim, then stop |
| `/sky delay` | `on` waits a moment so it looks human, `off` is fastest |
| `/sky mode` | `and` = every rule must pass (default), `or` = any one |
| `/sky tz` | your timezone |
| `/sky end` | stop it commenting, but leave it running |
| `/sky quit` | close the program completely |
| `/sky status` | what it's set to now, and which version this is |
| `/sky why` | why the last posts were skipped |
| `/sky channels` | list channels you're in |
| `/sky wipe` | log this account out and forget it, so another one can sign in |
| `/start` | the guide, in English or Burmese |

Prices are read however the seller writes them — `11,000ks`, `15000mmk`, `15000 ကျပ်`,
`price : 7500`, `15k`. Any number under 1000 is ignored, because that's where dates and
item counts live.

## Before it can work

**Join the comment group.** Open a post in the channel, tap the comments, tap **Join**.
A channel and its comment group are two separate memberships, and comments go to the
group. It refuses to start without this and tells you so.

## Deleting the app does not delete your account

Your keys, login and rules are not inside the app. They live in
`~/Library/Application Support/SkysFirstComment/`, so an update doesn't log you out —
and neither does dragging the app to the Trash and downloading it again.

So when the program notices it is **a different copy than the one that ran last time**,
it stops and asks before signing you back in:

```
  OLD DATA FOUND ON THIS COMPUTER

    logged in as : Sky (@example)
    watching     : @someshop

    [o]  old  - carry on with this account
    [n]  new  - log out, forget it all, set up another

  o or n:
```

`n` logs the old account out, deletes everything, and asks for the new account's keys
straight away — no need to reopen it.

It asks **once per copy**, not every launch, and never on a server where nobody is
there to answer. An update and a fresh install are identical from inside the program —
deleting an app leaves nothing behind to notice — so it asks rather than guessing and
wiping a login you wanted to keep.

## Using a different account

Send `/sky wipe` in Saved Messages. It asks first, and only `/sky wipe yes` goes
through — one stray word should not be able to log you out of Telegram.

It deletes the two api keys, the login file and every rule you had set, then logs the
account out at Telegram's end. **Nothing about the old account is kept**, so there is
nothing to leak and nothing to undo. Open the app again on the computer and it asks the
new account for its keys, phone number and code, exactly like a first run.

`firstment --wipe` does the same from the terminal.

`firstment --reset` only deletes the files. It cannot log out — with the login gone
there is nobody left to log out — so Telegram keeps listing that session until you end
it under **Settings → Devices**. `--wipe` and `/sky wipe` are the clean ones.

## Only one copy at a time

The login is a single file and only one copy may hold it. A second copy exits with
*already running*. `/sky end` stops it commenting but keeps it listening, so it stays
holding that file — send `/sky quit` to close it properly, or quit its Terminal window.

## Two things worth knowing

**`/sky max` is what stops you buying the whole sale.** A sale isn't one post — it's
fifteen, a minute apart, and every one matches a price rule. Set the number you actually
want. It won't run with no rules at all.

**Speed is mostly distance.** `--check` prints your round trip to Telegram and which
datacenter your account lives in. Under 30 ms is a well-placed server; 500 ms is a home
connection, worse over a VPN. The program's own overhead is a few milliseconds —
everything else is network. See [`deploy/`](deploy) for running it on a small server in
the right city.

## Terminal options

```
firstment            run it
firstment --check    connection, latency, and what it's set to
firstment --list     channels this account is in
firstment --watch    log what arrives, never comment
firstment --wipe     log out, then forget this account completely
firstment --reset    delete the files only - cannot log out
firstment --version  which version this is
```

## Notes

Python 3.9+, [Telethon](https://docs.telethon.dev). One process per account.

Your login is stored in `~/Library/Application Support/SkysFirstComment/` (or next to the
script). **Treat that folder like a password** — anyone with it is signed into your
account.

Sending identical comments within milliseconds, every time, is noticeable to whoever runs
the channel. `/sky delay on` is the default for that reason.

## Licence

MIT
