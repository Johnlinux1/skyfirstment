# Running it on a server

Only worth doing once it works on your own machine. This buys latency, nothing else.

`--check` prints which Telegram datacenter your account uses. Rent a small VPS in that
city — anywhere else and you've paid for nothing.

| datacenter | city |
|---|---|
| DC1, DC3 | Miami |
| DC2, DC4 | Amsterdam |
| DC5 | Singapore |

```bash
scp -r firstment USER@SERVER:~/
ssh USER@SERVER
cd ~/firstment && bash deploy/setup.sh
./.venv/bin/python firstment.py --check
```

Round trip should be under 30 ms. If it isn't, the server is in the wrong place.

Then keep it running:

```bash
sudo cp deploy/firstment.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now firstment
journalctl -u firstment -f
```

Edit the service file first — replace `REPLACE_WITH_YOUR_USER` in three places.

`firstment.session` is a live login to your account. Copy it with `scp`, never over
chat or email.

Signing in from a new country is exactly what Telegram's anti-theft checks look for.
Do the first `--check` from the server well before a drop you care about.
