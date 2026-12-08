# Home & Family Hub — SysAdmin Reference

Operational reference: deployment, backups, running the system, secrets, one-off scripts, known issues. See `docs/ARCHITECTURE.md` for design/schema/code-structure.

---

## 1. What the System Is

A single-tenant FastAPI web app that ingests bank statements/bills (PDF/image, via upload or historical backfill), extracts transactions with Claude, classifies them against a merchant/nature taxonomy, and surfaces them through a Dashboard, a filterable Transactions view, a Utilities consumption view, an auto-maintained Wiki of standing facts, and a Todo list. One family's data, one deployment, no multi-tenancy, no public signup — access is gated entirely by Cloudflare Access.

---

## 2. Where Everything Lives

**VPS**: Hetzner, `167.233.51.113`, hostname `ergon-prod-01`. Shared with other apps of Pedro's (each in its own dedicated system user — this VPS is not exclusive to Home & Family Hub).

| What | Where |
|---|---|
| App code | `/srv/home-hub/app/` (a git checkout, `origin` = the `home_hub` GitHub repo, `main` branch) |
| Virtualenv | `/srv/home-hub/venv/` (Python 3.14.4, `python3 -m venv`, no system-site-packages) |
| Database | `/srv/home-hub/app/data/home_family.db` (SQLite, single file) |
| Uploaded/imported documents | `/srv/home-hub/app/app/static/documents/` (~23 MB at last check) |
| Paper previews | `/srv/home-hub/app/data/previews/` — the first page of each PDF as a small picture, drawn by `pdftoppm` the first time its page is opened (PLAN step 11c). A cache: not backed up, safe to delete, redrawn on demand |
| Systemd unit | `/etc/systemd/system/home-hub.service` |
| Background-job units | `~home-hub/.config/systemd/user/{home-hub-scheduler.service,home-hub-scheduler.timer,home-hub-scheduler-long.service,home-hub-scheduler-long.timer,home-hub-telegram.service}` — two scheduler timers (every 5 minutes) start the scheduled jobs in two lanes (since 2026-11-20, PLAN D5): `home-hub-scheduler` the quick ones (mailbox check, phone notices, statement reminder, things to check), `home-hub-scheduler-long` the long ones (bank sync, wiki check, backup, paper text, privacy self-test), so a long job never holds up the mailbox; the Telegram bot is the one long-running unit. These are systemd **user** units of the `home-hub` account (no sudo, no root system-unit dir); installed/refreshed from `deploy/systemd/` on every deploy by `deploy/install_user_units.sh` |
| Nginx site | `/etc/nginx/sites-enabled/home-hub` |
| Env file | `/srv/home-hub/app/.env` (loaded both by systemd's `EnvironmentFile=` and by `python-dotenv` at app startup) — also holds the channel settings `HUB_IMAP_*` / `HUB_TELEGRAM_*` (see §6) |
| Hub mailbox | A dedicated Gmail address (e.g. `cdafamily.hub@gmail.com`), created and handed over by Pedro (manual step M1) — never Pedro's personal Gmail |
| Hub Telegram bot | A dedicated bot created via @BotFather (manual step M2), **not** the Recipes bot — its username and token are handed over by Pedro, never committed |
| System user | `home-hub`, uid 995, gid 982, **no root**, no login shell for interactive use — GitHub Actions SSHes in as this user directly |

**Local repo**: `/home/pedro/Desktop/Claude_Corner/Personal/Home & Family/` is a *subtree* of the larger `Claude_Corner/Personal` monorepo — see `git subtree` note in §7.

**Live URL**: `https://hub.cdafamily.casa` — behind Cloudflare (DNS + proxy) and Cloudflare Access (identity-aware auth, see §6). Nginx only accepts connections from Cloudflare's IP ranges (`/etc/nginx/cloudflare-allow.conf`) plus localhost — the origin IP cannot be used to bypass Access. Nginx proxies to uvicorn on `127.0.0.1:9001` (loopback only, never exposed directly).

---

## 3. Deploying

**This release (House tab)** applies **four migrations**: `3b7e9c1d2f40` (House domain, `category` + `fields_json` on documents), `9c4d2a7e5b18` (knowledge layer: wiki claims/claim-sources/log, **the second of which backfills wiki claims from existing wiki pages**), `c5f1a8e3d902` (wiki links, `REVIEW` log operation, legacy ingest log entries) and `e7b3d1f4a6c8` (the `records` table; `wiki_claims.note`; `wiki_claim_sources.record_id`/`withdrawn_at`, made nullable on `document_id`; `wiki_log.record_id`; `todos.record_id` — the final head for this release). Take the usual snapshot **before pushing**:

```bash
ssh root@167.233.51.113
cp /srv/home-hub/app/data/home_family.db /root/home_family_pre_house_tab_$(date +%Y%m%d).db
```

**Fully automatic on every push to `main`** — no manual deploy step exists or should be added.

```
git push  (main branch, home_hub remote)
      │
      ▼
GitHub Actions (.github/workflows/deploy.yml)
      │  appleboy/ssh-action@v1.2.0, as user `home-hub` (no root), key = secrets.DEPLOY_SSH_KEY_HOMEHUB
      ▼
cd /srv/home-hub/app
git pull --ff-only
source ../venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
sudo /bin/systemctl restart home-hub    # home-hub has a narrow, passwordless sudo rule for exactly this
sleep 2
sudo /bin/systemctl is-active home-hub  # step (and this) fails the whole Action if the service didn't come back up
bash deploy/install_user_units.sh       # installs/refreshes the ingestion-channel user units, no sudo
sleep 3
systemctl --user is-failed --quiet home-hub-telegram && exit 1  # fails the Action if the bot is crash-looping
```

**One-time prerequisite, root, before the first deploy of the ingestion channels:**
`ssh root@167.233.51.113 'loginctl enable-linger home-hub && ls -d /run/user/995'` — without this,
`home-hub` has no `/run/user/995` and `install_user_units.sh` fails immediately with a clear message
rather than half-installing anything. Timing gotcha: `/run/user/995` can appear a few seconds after
`enable-linger` returns (`user@995.service` is still starting), so the `ls` half of that one-liner
can fail on first run even though linger was enabled correctly — re-check after a few seconds before
concluding it didn't work. Done on 2026-09-26 (Linger=yes, user@995 active, /run/user/995 present).

A Telegram bot with no token set (`HUB_TELEGRAM_BOT_TOKEN` unset) exits 0 immediately and shows as
`inactive`, not `failed` — so the very first deploy of this feature passes before Pedro has done his
manual setup (M1/M2/M4). Only a bot that's configured but crash-looping shows as `failed` and fails
the Action.

**This repo is a subtree**, not a standalone git repo — the working directory you edit in day-to-day
(`Personal/Home & Family/`) lives inside the larger `Claude_Corner/Personal` monorepo. Pushing to
`main` on GitHub does **not** happen via a normal `git push` from this directory. It happens via:

```bash
git subtree push --prefix="Home & Family" home_hub main
```

run from the `Claude_Corner/Personal` monorepo root, where `home_hub` is a remote pointing at
`github.com/pilomeida/home_hub`. Forgetting `--prefix` or running a plain `git push` from inside
`Home & Family/` will not do what you want — there is no `.git` directory inside `Home & Family/`
itself. See the `ref_home-hub-github` memory entry.

**GitHub secret**: `DEPLOY_SSH_KEY_HOMEHUB` — a private key whose public half is authorized in
`/home/home-hub/.ssh/authorized_keys` on the VPS, scoped to the `home-hub` user only (not root).
This is a **different** deploy key from `github_deploy` (used for the separate `IG-recipes_hub` app
on the same VPS, and the key that was used once, deliberately, as a stopgap to reach this VPS as
**root** — see §9 "Known Issues" — for operational tasks the `home-hub` deploy key can't do, since it
has no sudo beyond restarting its own service).

**Health check**: `GET /health` is the one route excluded from Cloudflare Access middleware, so it's
reachable for uptime checks without an Access session. The deploy workflow itself checks liveness via
`systemctl is-active`, not an HTTP call.

**Known issue (resolved, no action needed):** House floor plans accept **videos**. Nginx's
`client_max_body_size` for the `home-hub` site (`/etc/nginx/sites-enabled/home-hub`) already has
`client_max_body_size 100m;` — verified 2026-09-26. Raising it further would not help: all traffic
reaches the Hub through Cloudflare, which caps request bodies at 100 MB on this plan, so 100 MB is
the real ceiling regardless of the Nginx setting. That's roughly 40s of 1080p phone video or 15s of
4K. An oversized upload currently fails with a raw Cloudflare/Nginx 413 page — a friendly in-app
size check and message is backlogged (see build log 2026-09-26). Note also that uploads are read
fully into memory by the app — keep videos short.

**Migrations run automatically as part of every deploy** (`alembic upgrade head`, no
`DATABASE_PATH` override — it deploys against the real file, by design, using the env file's own
`DATABASE_PATH`). This means a bad migration ships live the moment it's pushed to `main` — there is
no staging environment. Test migrations against a scratch copy of the database locally before
merging to `main` (see the migration discipline note in ARCHITECTURE.md's Design Decisions).

---

## 4. Running the System

```bash
# Status / logs
sudo systemctl status home-hub
sudo journalctl -u home-hub -f          # live tail
sudo journalctl -u home-hub --since "1 hour ago"

# Restart (normally only the deploy workflow does this)
sudo systemctl restart home-hub

# Manual run for debugging (NOT how production runs — bypasses systemd)
cd /srv/home-hub/app
source ../venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 9001 --reload
```

`Restart=always`, `RestartSec=5` — a crash self-heals within 5s; check `journalctl` after any
unexpected downtime to see why it died, since systemd will have already restarted it by the time
you look.

**Ingestion channels** (email poller, Telegram bot) — systemd **user** units of `home-hub`, so every
command needs `XDG_RUNTIME_DIR` and runs as that user, not root directly:

```bash
# Channel status / logs (as root)
sudo -u home-hub XDG_RUNTIME_DIR=/run/user/995 systemctl --user status home-hub-telegram home-hub-scheduler.timer
sudo -u home-hub XDG_RUNTIME_DIR=/run/user/995 systemctl --user list-units --failed
journalctl _SYSTEMD_USER_UNIT=home-hub-telegram.service --since "1 hour ago"
journalctl _SYSTEMD_USER_UNIT=home-hub-scheduler.service --since today        # mailbox checks, notices, reminders
journalctl _SYSTEMD_USER_UNIT=home-hub-scheduler-long.service --since today   # bank sync, wiki check, backup, paper text
# Check the mailbox right now: press "Run now" on the Mailbox check job at /schedules (or, from the shell:)
sudo -u home-hub XDG_RUNTIME_DIR=/run/user/995 systemctl --user start home-hub-scheduler.service   # runs the quick jobs that are due (home-hub-scheduler-long.service: the long ones)
```

Mailbox folders the poller uses (never read/unread flags — a person browsing the mailbox can't
disturb the poller, and content-hash dedup makes reruns harmless):
- Mail that failed stays in the mailbox's `Hub-Failed` folder. To retry it, move it back to Inbox;
  this is safe because duplicates are skipped.
- `Hub-Ignored` holds mail from senders who aren't on the allowlist, and mail with no usable
  attachment (e.g. a link-only e-invoice).
- Successfully filed mail moves to `Hub-Processed`.

**The Hub's scheduler** (`home-hub-scheduler.timer`, every 5 minutes, on the clock) — same systemd **user** units of `home-hub` as the
ingestion channels above. It runs every job whose schedule says it is due: **Mailbox check** (every 10 minutes), **Statement reminder** (daily 09:00; sends only when due), **Bank sync** (07:30, 13:00, 18:30 Lisbon; at most 4 a day, refused above that), **Wiki check** (Sundays 04:30). Every schedule is edited on the Hub at `/schedules`; nothing on the server changes when one is edited. The old fixed timers `home-hub-wikilint`, `home-hub-banksync`, `home-hub-reminder` and `home-hub-mailpoll` are retired (the deploy script stops and removes them):

```bash
# As home-hub (after su -s /bin/bash home-hub, or sudo -u home-hub with XDG_RUNTIME_DIR set)
systemctl --user list-timers home-hub-scheduler.timer   # the one clock for every scheduled job
journalctl --user -u home-hub-scheduler
# how often each job runs is set on the Hub: /schedules (the old fixed timers are retired)

# Manual run, as the home-hub user
cd /srv/home-hub/app && ../venv/bin/python -m app.jobs.wiki_lint
```

**Running a one-off script against production** (see §8 for the script inventory):

```bash
ssh root@167.233.51.113
cd /srv/home-hub/app
cp data/home_family.db /root/home_family_pre_<description>_$(date +%Y%m%d).db   # ALWAYS back up first
sudo -u home-hub /srv/home-hub/venv/bin/python scripts/<script>.py
```

Run as `sudo -u home-hub`, not as root directly — the venv and file ownership are `home-hub`'s;
running as root would leave root-owned files/locks the service user can't clean up.

**Long-running scripts** (a full historical backfill, a large chunked import): the SSH session
itself is not reliable for holding a multi-minute foreground command open — two separate incidents
this project (a classification backfill and the Revolut import) saw the local SSH call hang or drop
mid-run even though the remote process kept running fine. The reliable pattern:

```bash
ssh root@167.233.51.113 "cd /srv/home-hub/app && nohup sudo -u home-hub /srv/home-hub/venv/bin/python scripts/<script>.py > /tmp/<script>.log 2>&1 & disown; echo PID:\$!"
# then poll with FRESH ssh connections, not one held-open channel:
ssh root@167.233.51.113 "ps aux | grep <script>.py; tail -20 /tmp/<script>.log"
```

---

## 5. Backup Strategy

Three layers (set up 2026-11-09 unless noted):

1. **Hub nightly, on the VPS** — the Hub itself writes `home_family_<date>_0300.db` to `/srv/home-hub/app/data/backups/database/`, plus a `before-migration/` copy per migration. Same disk: protects against bad data, not against losing the server.
2. **Whole-VPS nightly, off the server — `vps-backup`** (`/usr/local/bin/vps-backup`, run by `vps-backup.timer` at 03:40 Europe/Lisbon, as root). Uploads to OneDrive via rclone remote `onedrive_pathwaygtm:` (Pedro's only OneDrive), folder `BACKUP-VPS-ergon-prod-01/`:
   - `daily/<date>/databases.tar.zst` — every SQLite DB under `/srv` and `/opt` (taken with `.backup`, integrity-checked; file names are the path with `/` → `_`, ending `.db.db`).
   - `daily/<date>/files.tar.zst` — code, `.env` files, `/srv/home-hub/secrets`, nginx, systemd units, ufw, sshd config, package list, root crontab. Excludes venvs, caches, `.git` and the recipe photos/PDFs.
   - `latest/` — recipe photos and cookbook PDFs, copied (never deleted).
   - Each run is a **whole** snapshot, not a diff. Kept: 14 daily + every Sunday for 8 weeks (~10 GB).
   - **Not encrypted** (Pedro's decision, to avoid a lost passphrase): the OneDrive holds API keys, bank tokens and family data readable by anyone who gets into that account — keep that account's login and 2-step verification strong.
   - Result of the last run: `/var/backups/vps/last-status` (starts `OK` or `FAILED`); log: `journalctl -u vps-backup`.
   - **Alerts (2026-11-09), by Telegram to Pedro only** (through the Hub's bot; token read from the Hub's `.env` at send time, chat id in `/etc/vps-backup-alert.chat`): (a) `vps-backup.service` has `OnFailure=vps-backup-alert.service` → message at once, in what/why/what-to-do form; (b) `vps-backup-check.timer`, daily 08:30 Lisbon, alerts if the status is not `OK`, is older than 30 h, or OneDrive's newest `daily/` folder is more than 1 day old; on Mondays it sends a short "all fine" note, so silence on a Monday means the checker itself is dead. Scripts: `/usr/local/sbin/vps-backup-{alert,failed,check}`. Failed sends are logged to `/var/log/vps-backup-alert.log`. If the Hub bot token is revoked or changed, alerts follow it automatically; if the Hub is removed, they stop. A server that is switched off sends nothing — there is no outside "dead-man" monitor.
3. **Recipes, own job** — `recipe-app-backup.timer` (03:15 UTC) → `/var/backups/recipe-app` (same disk).

First run and restore test: 2026-11-09 (Hub, recipes and gateway DBs restored from OneDrive with identical row counts).

**Restore from OneDrive** (whole-server loss or bad data):

```bash
rclone copy onedrive_pathwaygtm:BACKUP-VPS-ergon-prod-01/daily/<date> /root/restore/
mkdir /root/restore/db && zstd -dc /root/restore/databases.tar.zst | tar -x -C /root/restore/db
# Hub DB: /root/restore/db/srv_home-hub_app_data_home_family.db.db  -> copy over data/home_family.db as below
# code/config: zstd -dc /root/restore/files.tar.zst | tar -x -C /   (extracts srv/, opt/, etc/)
```

**Restore procedure** (manual, from a snapshot — a local one under `data/backups/` or `/root/home_family_pre_*.db`, or the file restored above):

```bash
ssh root@167.233.51.113
sudo systemctl stop home-hub
cp /srv/home-hub/app/data/home_family.db /root/home_family_before_restore_$(date +%Y%m%d_%H%M%S).db  # snapshot the bad state too, just in case
cp /root/home_family_pre_<description>_<date>.db /srv/home-hub/app/data/home_family.db
chown home-hub:home-hub /srv/home-hub/app/data/home_family.db
sudo systemctl start home-hub
sudo systemctl is-active home-hub
```

Uploaded documents: no `static/documents` folder exists on the VPS as of 2026-11-09 (the `vps-backup` archive takes all of `/srv/home-hub` regardless) — confirm where document files are stored before relying on it.

---

## 6. API Keys and Secrets

| Secret | Where it lives | Purpose |
|---|---|---|
| `LLMSEL_URL`, `LLMSEL_WORKER`, `LLMSEL_TOKEN` | `/srv/home-hub/app/.env` on the VPS (never committed — `.env.example` in the repo has placeholder values only) | Connection to Pedro's LLM gateway (llmsel) on the same VPS at `127.0.0.1:8010`. Every LLM call (document classification, bill/statement extraction, merchant resolution, wiki assessment, Ask, wiki lint) routes through it; the gateway picks the supplier, so the Hub names no model and holds no provider key. The token is issued by the gateway admin — it is not a provider key. Replaces `ANTHROPIC_API_KEY` (out of credit as of 2026-09-26, retired with the 2026-09-27 gateway retrofit) |
| `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD` | Same `.env` | Cloudflare Access JWT verification (`app/auth.py`) — team domain for the JWKS endpoint, AUD tag identifying this specific Access application |
| `DEPLOY_SSH_KEY_HOMEHUB` | GitHub repo secret (`pilomeida/home_hub` → Settings → Secrets) | CI/CD SSH auth as the `home-hub` user, used only by `.github/workflows/deploy.yml` |
| `HUB_IMAP_PASSWORD` | Same `.env` | A Gmail **app password** (16 letters) for the dedicated Hub mailbox — not the mailbox's real login password. Revoke or regenerate it from the Hub's own Google account (Security → App passwords), never Pedro's personal account |
| `HUB_ELECTRICITY_REVIEW_FOR` | Same `.env` (not secret, kept out of git) | The sign-in email of the person the quarterly electricity review is for (PLAN step 18h): only they see its Home card and can press "I've gone through it". Unset, the job `electricity_review` makes no review and says so on Problems. Its workbook lives in `data/electricity/` next to the database (`workbook.xlsx`, a copy per quarter); started 2026-12-08 from Pedro's own workbook |
| `HUB_TELEGRAM_BOT_TOKEN` | Same `.env` | Auth token for the Hub's dedicated Telegram bot. Regenerated via @BotFather's `/revoke` command if it ever leaks — whoever holds it fully controls the bot |
| `ENABLE_BANKING_KEY_PATH` → `/srv/home-hub/secrets/enable_banking.pem` | A private RSA key file, owner `home-hub`, mode 600, directory mode 700. **Secret.** Never in git, never in `.env` itself (only its path is) | Signs every request to Enable Banking (bank auto-capture). If it leaks: delete the app in the Enable Banking control panel and register a new one |
| `ENABLE_BANKING_APP_ID` | Same `.env` | **Not secret** — the Enable Banking application id (`af59dffc-c66c-44d9-a7c6-c4bb1a708ea4`); also the key's identifier in each request |
| `HUB_IMAP_ALLOWED_SENDERS`, `HUB_TELEGRAM_ALLOWED_USERS` | Same `.env` | **Not secret** — plain allowlists (email addresses; Telegram numeric ids mapped to names) gating which senders' attachments reach the LLM classifier at all. An email passes if its `From` is listed **or** Gmail's `X-Forwarded-For` stamp names a listed account — family members use Gmail forwarding rules, which keep the bill's original `From`. Both headers are forgeable; acceptable because every document still waits in the Inbox for human approval |

All of the `HUB_*` channel settings live **only** in `/srv/home-hub/app/.env` — same place as
`LLMSEL_TOKEN` (and the channel settings) — and are optional: every channel setting left unset simply keeps that channel
switched off (`imap_configured` false, or an empty bot token), and the web app boots the same either
way.

**Cloudflare Access** gates every route except `/health`. `CloudflareAccessMiddleware`
(`app/auth.py`) verifies the incoming JWT (from the `Cf-Access-Jwt-Assertion` header or
`CF_Authorization` cookie) against Cloudflare's JWKS via `PyJWKClient`, checking signature, audience
(`CF_ACCESS_AUD`), and issuer (derived from `CF_ACCESS_TEAM_DOMAIN`). On success it attaches the
verified email to `request.state.user_email`; on failure, 403. The app itself has **no login system,
no session store, no password anywhere** — identity is entirely Cloudflare's problem.

**No secret has ever been committed to the repo** — `.env` is gitignored; `.env.example` ships
placeholder values only (`sk-ant-your_key_here`, etc.).

---

## 6b. Bank connections (automatic transaction capture)

Santander Portugal and Revolut are read through **Enable Banking** (Restricted Production tier: free, only accounts Pedro linked himself in the Enable Banking control panel, application "CdA Home Hub - Financials"). Code: `app/services/bankapi/`, job `app/jobs/bank_sync.py`, screens under **Financials → `/financials/bank/`**. Design and review history: `docs/superpowers/plans/2026-10-04-bank-auto-capture.md`.

- **Schedule:** the Hub's scheduler (job "Bank sync" on `/schedules`) runs at **07:30, 13:00 and 18:30 Lisbon time** by default; the times can be changed there, but a schedule that could start more than **4** runs a day is refused when saved. Each run asks every mapped account for new booked transactions and stores them like statement lines (one rolling "automatic bank sync" document per account).
- **Budget:** banks allow **4 unattended requests per account per 24 h**. Scheduled runs use 3; the **Sync now** button uses the 4th. The Hub counts calls itself (`bank_api_calls`) and refuses a 5th.
- **Renewal every ~180 days:** the bank access expires (limit set by each bank). A banner appears on the Bank connections page and Bills & Bank 14 days before; press **Renew**, approve in the bank's app. Mappings and sync history carry over automatically; the old connection is retired.
- **No statement uploads for a synced account.** Once an account is live, stop uploading its PDF statements: the sync matches new bank lines against already-imported ones (same account, direction, amount to the cent, ±2 days) so history isn't doubled, but a statement uploaded *later* for the same period would double-count the API lines.
- **Check it:** the Bank sync card on `/schedules` (last result in plain words, run history, "Run now"); `journalctl --user -u home-hub-scheduler-long -n 50`; dry run (fetches, saves nothing, still uses one call): `cd /srv/home-hub/app && ../venv/bin/python -m app.jobs.bank_sync --dry-run`.
- **Key install (one time):** copy the downloaded `<application id>.pem` to `/srv/home-hub/secrets/enable_banking.pem` (owner `home-hub`, mode 600), add `ENABLE_BANKING_APP_ID=` and `ENABLE_BANKING_KEY_PATH=` to `/srv/home-hub/app/.env`, then delete the downloaded copy.
- **Redirect URL** registered in Enable Banking: `https://hub.cdafamily.casa/financials/bank/callback` (must match exactly).


**One login per person; what the bank returns is what the Hub gets (2026-10-19).**
- Connections belong to a person (`BankConnection.owner`; Rute's row is "Santander Totta (Rute)"). Renewing only replaces a connection of the same bank *and* person.
- The consent screen has no ticks: approving authorises everything on its list, and the **bank decides which accounts the session returns**. Rute's login returned only the joint current account `…2052` (not her card 5990), three times, while Pedro's login returned his card and the current account from the first connection. The Hub keeps every account the bank returns; see what a session holds, read-only, with `GET /sessions/{session_id}` (`accounts_data`) through `EnableBankingClient._request`. The auth request sends only the bank, the personal-customer type, a validity date and the return URL (no account scope).
- **The joint account can appear in two logins.** Mapping it twice stores every line twice. The Map page now refuses a Hub account, or an IBAN, that another live connection already feeds, and connecting a second login no longer auto-maps an account that is already fed (`feeding_elsewhere` in `connect.py`). If duplicates ever appear: back up the DB, unmap the link, delete the lines of the wrong account (they carry the bank's reference, so the right account still has them).
- **A card the bank doesn't return** is loaded from its monthly statements instead: `python scripts/add_rute_card_statements.py <statement PDFs> [--apply] [--app-line DD-MM-YYYY:AMOUNT:TEXT]` (dry run by default). It checks each statement's lines against its own opening and closing balance, keeps each PDF as a document, stores the lines on the card account (charges as bank costs, payments as transfers, purchases in Needs Review), and turns the "Rute card (not itemised)" payments back into transfers. Re-running adds nothing twice. The card's debt on the Hub should equal "Saldo utilizado" in the Santander app.


### Web search (papers for what was bought, PLAN step 15)

The job "Papers for what was bought" searches through the **llmsel gateway's own search door** (`POST /search`,
llmsel's `docs/WORKER_CONTRACT.md`, "Web search"): one search phrase in (an item's and a shop's names, nothing
else; the gateway refuses more), OpenRouter's web search with the Exa engine out, about $0.007 a search, each one
in llmsel's usage log and under its spending cap. No key in the Hub. If the gateway has no OpenRouter key the job
writes one problem ("No manuals or return policies were looked for online"). The pages found are downloaded by the
Hub itself with a plain user agent; PDFs kept as they are, web pages made into PDFs
(`app/categories/house/item_papers.py`, `app/services/web_search.py`).

---

## 6c. Google Calendar (appointments)

Appointment letters filed as Health papers become events on the family Google Calendar (decision D21: when, where, who, how to reach them, reminders, and a link back to the Hub; never the reason). Code: `app/integrations/google_calendar.py`, `app/categories/health/appointments.py`; sign-in helper `scripts/google_calendar_auth.py`. The Hub writes events with the `calendar.events` scope only. Until all four settings below are set, the calendar is off and nothing is sent.

1. **Google Cloud Console:** create a project, enable the **Google Calendar API**, configure the **OAuth consent screen** (External), then **publish it before going on**: on the consent screen page press *Publish app* so that *Publishing status* reads **In production**. Google then shows an "unverified app" warning when you sign in; that is fine for personal use (press *Advanced*, then *Go to … (unsafe)*). Do not leave it in *Testing*: in Testing mode Google expires the token after 7 days and the calendar silently stops working. Then create an **OAuth client** of type **Desktop app**. Note its client ID and client secret.
2. **On Pedro's computer (only after the consent screen is published):** run `python scripts/google_calendar_auth.py <client_id> <client_secret>`. Sign in with the Google account that can edit the family calendar. The script prints a line `GOOGLE_OAUTH_REFRESH_TOKEN=...`; copy it.
3. **In Google Calendar:** open the family calendar → *Settings and sharing* → *Integrate calendar*, and copy the **Calendar ID**.
4. **On the VPS:** add `GOOGLE_CALENDAR_ID`, `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` and `GOOGLE_OAUTH_REFRESH_TOKEN` to `/srv/home-hub/app/.env`, the same file as `HUB_TELEGRAM_BOT_TOKEN`. Then `sudo systemctl restart home-hub`.
5. **Check:** file an appointment letter. The event should appear on the calendar, with reminders at 1 day and 2 hours before. The Problems page should show no "Calendar" entry.

Treat the client secret and the refresh token as secrets (see §6). Revoke the refresh token from the Google account's security settings if it leaks.

---

## 7. Costs

- **Anthropic API**: the only recurring per-use cost. Sonnet 5 for document/statement extraction
  (the expensive calls — full-page PDF vision input), Haiku 4.5 for cheap classification calls
  (document-type detection, merchant resolution, wiki-worthiness). One incident this project: the
  API key hit its credit limit mid-ingestion (see the `account-statement_2022-08-01_...` entry in
  §9) — worth keeping an eye on usage if more large historical backfills are planned, since a
  multi-hundred-page statement import can burn through a lot of extraction calls in one run.
- **Ingestion channels**: one Haiku 4.5 call per channel attachment (email or Telegram), the same
  cheap classifier model the existing document classifier uses. The sender/user allowlists
  (`HUB_IMAP_ALLOWED_SENDERS`, `HUB_TELEGRAM_ALLOWED_USERS`) cap the exposure — mail from an
  unknown sender, or a Telegram message from an unknown user, is ignored before any LLM call.
- **Ask and Lint use `claude-opus-5-5`** — the most expensive model in this app, chosen for
  quality over the two knowledge-layer operations that talk directly to a person. Ask makes one
  call per tool round-trip (usually 2–4 per question, bounded at 8); token counts per question are
  stored on `ask_turns` (`input_tokens`/`output_tokens`). Lint makes one call per implemented
  domain per weekly check (currently 2: Financials, House), plus the deterministic checks which
  make no LLM calls at all.
- **Hetzner VPS**: shared fixed cost across multiple of Pedro's apps — not itemized per-app.
- **Cloudflare**: DNS + Access, on the free/included tier for this domain as far as this app is
  concerned (no paid Cloudflare feature is in use here).
- **No other paid services.**

---

## 8. One-Off Scripts Inventory

Everything in `scripts/` is a **historical/administrative** script, not reviewed application code —
each one exists to backfill or repair real production data once, and each has its own docstring
explaining exactly what it does and whether it's safe to re-run. None of them are wired into any
scheduled job; every run so far has been triggered by hand.

| Script | Purpose | Idempotent? | Run so far (production) |
|---|---|---|---|
| `backfill_electricity_history.py` | Ingests a historical Excel export of electricity readings (ground truth, no LLM calls) into Document + Transaction + UtilityReading | Yes | Run once during the Utilities feature's original rollout |
| `backfill_documents.py` | Historical bulk import of existing documents; now goes through the ingestion core (`receive_file` / `finalize_document`) like every other upload path | Yes | Unknown |
| `backfill_transaction_classification.py` | Runs the shared `classify_transaction()` over every Transaction/Document currently missing classification | Yes — filters on `merchant_id IS NULL` | Run **3 times** against production: (1) full historical Santander backfill after sub-project 3 merged, (2) a resumed continuation after an SSH-drop interrupted run 1 partway through, (3) after the Revolut import, to classify the 1,122 new transactions (1 error both times: transaction #3092, `'parking' is not a valid Category` — pre-existing, not caused by any classification-engine bug; still open, see §9) |
| `merge_duplicate_merchants.py` | Merges exact-case-insensitive-`canonical_name` duplicate `Merchant` rows (repoints their transactions, deletes the duplicate) | Yes, by construction | Run **twice**: after the Santander backfill (503 merged, 761 repointed, 0 errors), and again after the Revolut import (227 merged, 313 repointed, 0 errors) — expected to need re-running after any future large import, since each institution's provider-string format tends to slip past `normalize_provider()`'s rules tier in its own way |
| `backfill_revolut_pedro_account.py` | Chunked import of Pedro's own Revolut current account (Jan 2024–present) out of a 221-page combined 5-sub-account family statement, sliced into per-month PDF page ranges and run through the normal extraction pipeline once per month (the whole statement is far too large for one extraction call) | Yes — skips any `(year, month)` that already has a `Document` row | Run once: 32/32 months succeeded, 1,122 transactions created, 0 errors. **⚠ Currently exists only on the VPS filesystem** (`/srv/home-hub/app/scripts/`), uploaded by `scp` — **not yet committed to the local git repo**. Should be added to the repo to match how the other scripts here are version-controlled; it's the one loose end from this import. Explicitly does **not** cover Matias's or Vicente's Revolut sub-accounts/pockets — out of scope by deliberate user decision, not yet started |
| `settle_wiki_subjects.py` | PLAN 6a/6b: gives each wiki page its subject, makes a provider's other spellings aliases, folds duplicate fact keys | Yes | Run 2026-11-20 after a backup: 21 pages, 4 aliases, 44 keys folded, 124 facts before and after |
| `english_names.py` | PLAN 6c: English names for the Portuguese Health areas, conditions and three wiki topics; the Portuguese stays an alias. Dry run unless `--apply` | Yes | Run 2026-11-20 after a backup: 8 areas/conditions, 3 topics; wiki pages and facts unchanged |
| `guess_waiting_again.py` | PLAN 12b: guesses the waiting Inbox papers again through the arrival path (rules, then one AI call at High); a failed guess keeps the old one. Dry run lists them; `--apply --limit N` in batches | Yes | Not run yet |
| `seed_household.py` | PLAN 12a: the family (Pedro, Rute, Matias, Vicente) and the 17 rooms as subjects; a known person is marked as family, not doubled; a second run changes nothing. Dry run unless `--apply` | Yes | Not run yet |
| `backfill_health.py` | Bulk-ingests a folder of existing health reports through the Inbox, the same path as Telegram and email. With `--auto-approve`, only papers the Hub is confident are Health are filed (at High); everything else waits in the Inbox. `.txt`, `.md` and `.DS_Store` files are skipped | Yes — files already received are skipped by content hash | Not run yet |

**`pypdf`** was `pip install`ed directly into the VPS's `home-hub` venv to support the Revolut
chunking script — deliberately **not** added to `requirements.txt`, since it's not an application
dependency, only needed to run that one script. Safe to `pip uninstall pypdf` from the venv once
that script is no longer expected to need re-running (e.g. once committed to git and confirmed
stable, or once it's clear no similar chunked import is imminent).

---

## 9. Known Issues

**4 documents in `NEEDS_ATTENTION`** (as of this writing — check `SELECT filename, failure_reason
FROM documents WHERE status='NEEDS_ATTENTION'` for current state, status is stored as the uppercase
enum name):

| Document | Failure reason | Notes |
|---|---|---|
| `EXTCON202208000356157688020.pdf` | `The PDF specified was not valid` (Anthropic API 400) | Likely a genuinely corrupt/malformed source PDF — needs manual inspection, not a retry |
| `EXTCON202403000356157688020.pdf` | `'atm_withdrawal' is not a valid TransactionType` | The extraction returned a transaction-type value the `TransactionType` enum doesn't have — either the enum needs a value added, or the extraction prompt needs tightening |
| `EXTCON202502280031000356157688020.pdf` | `'insurance' is not a valid TransactionType` | Same class of bug as above — looks like the LLM is sometimes returning a *category*-shaped string where a transaction *type* is expected |
| `account-statement_2022-08-01_2026-08-18_en-us_e5ee4c.pdf` | `Your credit balance is too low to access the Anthropic API` | Pure API-credit exhaustion at the time this document was processed, unrelated to the document itself — safe to simply retry once credits are topped up |

**Transaction #3092** (`'PARQUE UNIVERSIDADE LISB'`): fails classification with `'parking' is not a
valid Category` — the LLM proposes a category hint (`parking`) that `normalize_category()` doesn't
map to any `Category` enum value. Only 1 of 4,848 transactions affected; surfaced identically across
multiple backfill runs, so it's a stable, reproducible gap (either add a `parking`-related synonym to
`normalize_category`'s mapping, or add a dedicated `Category` value) rather than a flaky extraction.

**Backups:** see §5 (nightly off-server backup to OneDrive since 2026-11-09). Still take a manual snapshot before any destructive one-off script.

**Root access to this VPS was regained this project via the `github_deploy` key** (originally
provisioned for a *different* app's deploy pipeline, `IG-recipes_hub`) after the intended
credentials for direct root/SSH login were unavailable. This worked because that key happened to
already be authorized for root on this shared VPS — not because it was provisioned for Home & Family
Hub. Worth deliberately provisioning and documenting a proper root (or sudo-capable) credential for
this project specifically, rather than continuing to depend on a neighboring app's deploy key as a
side door.

**Out of scope, by explicit user decision** (not bugs, just not started): ingesting Matias's or
Vicente's Revolut current accounts/pockets (same source PDF, different page ranges, never
extracted); the Overview dashboard redesign (sub-project 2 of the Financial OS decomposition —
mockups/spec exist, no implementation).

## Gateway job for Health papers (2026-10-16)
Health papers are read through their own gateway job, `health_extraction` (rows in llmsel's `workload_types` and `worker_task_bindings`, worker `hub`): low reasoning effort, output ceiling 32000, same privacy rules as `vision_extraction`. Reason: GLM 5.3 Flash on Privatemode, at the medium effort `vision_extraction` carries, spent its whole output budget thinking and returned an empty answer (three gateway retries, ~10 minutes, nothing filed); at low effort a 3-page lab report reads in about a minute. Bank statements and the other readers still use `vision_extraction`, unchanged. The rows were added directly in `/opt/llmsel-data/llmsel.db` (the admin API sits behind Cloudflare Access); backup taken first: `/root/llmsel_pre_health_extraction_20261016.db` on the VPS. If the gateway database is ever rebuilt from seeds, re-create the job (POST `/admin/api/workload-types` with `effort: low`, `privacy_tier: private`, modalities text+image, then POST `/admin/api/bindings?worker=hub&workload_type=health_extraction`).

## Health reading: checks and the benchmark (2026-10-16)
**Checks.** Every Health reading of a PDF that carries text is compared with that text (`app/categories/health/checks.py`, run by `reading.py`): a value not printed on the paper marks that result doubtful; printed numbers the reading has nowhere trigger ONE short second model call about exactly those lines (at `house_high`, ~0.5 s). Whatever is still doubtful is stored in `health_entries.check_notes` and shown on the paper's page ("N things to look at", button "I've looked"). A scan or photo has no text to compare with, so it is not checked.

**Benchmark.** Real papers plus their confirmed readings live in `data/health_benchmark/<case>/{paper.*,expected.json}` on the VPS. The folder is git-ignored; never commit it. Run it before and after any change to the reader, prompt or gateway job (about 70 s per case (every paper is read twice), goes out at `house_high`):
```
cd /srv/home-hub/app && sudo -u home-hub /srv/home-hub/venv/bin/python scripts/health_benchmark.py run
```
Add a case from a paper in the Hub, after a person has corrected it on the paper's page: `... scripts/health_benchmark.py promote DOCUMENT_ID NAME`, then check `expected.json` and set `"reviewed": true`. `cintramedica-lab-2024-11` is reviewed (promoted from paper 199 on 2026-10-19; the earlier provisional copy is in /root/benchmark_cintramedica_provisional_20261019). Spacing around the dash or a colon in a reference is not counted as a difference. Two runs on the same paper can differ in how the model groups a few ambiguous rows; the benchmark shows exactly which.

**Paper context and reading again (2026-10-19).** The reader also returns four items of context, kept as private document fields: `indication` (why the paper was made), `clinical_notes`, `requested_by` and `performed_by`. The paper's page shows them in a "Why this was done" box, with a free-text box for papers that give no reason. To read filed papers again from the server (the same steps as the "Read again" button): `cd /srv/home-hub/app && sudo -u home-hub /srv/home-hub/venv/bin/python scripts/reread_health.py DOCUMENT_ID [DOCUMENT_ID ...]`. What a person typed into those papers' fields is lost, so back up the database first. A paper with no text layer (a scan) cannot be cross-checked against its own text.

**Written reports, topics and verification (2026-10-19).** The reader tells a lab *sheet* from a written *report*. A report's headings become **topics** (`/health/topics`): a family-wide baseline that the Hub proposes (never approved on its own) and a person approves, renames or merges. The same chapter in a later report lands on the same topic, and `/health/topics/<id>?person=<id>` shows one person's conclusions and numbers for it across papers. A merge of topics cannot be undone except from a database backup. Every health paper is read twice; where the two readings disagree, the paper's page lists it as a thing to look at (a note, not an error). "The outline looks right" on a report's page remembers that outline for the provider and guides later readings. So every paper costs two house_high reads. Migration `e3a9c5d1b742` adds the topic tables.

**Bills are not Health (2026-10-21).** Health papers carry no billing details: the reader neither reads nor stores amounts, and `medical_bill` / `claim_statement` are legacy categories (a paper already filed under one still opens, with a note to move it with "change"). A bill uploaded to Health stops with a message that points to "change"; bills are dealt with under Bills, reimbursement statements under Insurance. The `health_entries.amount_*` columns stay unused (additive-only migrations).

---

## 11. Server security (VPS `ergon-prod-01`)

Hardened 2026-11-09 after seeing ~4,800 failed SSH password attempts in 24 h:
- **SSH: keys only.** `/etc/ssh/sshd_config.d/10-hardening.conf` sets `PasswordAuthentication no` and `PermitRootLogin prohibit-password` (the cloud-init drop-in `50-cloud-init.conf` still says `yes`, but the `10-` file wins).
- **fail2ban** on the `sshd` jail (5 failures in 10 min → 1 h ban, growing to 1 week); see `fail2ban-client status sshd`.
- **ufw**: only SSH, 80, 443 open. App ports (8000–8006) listen on all interfaces but are blocked there; keep it that way.
- **unattended-upgrades** active. A kernel update needs a **reboot** (`/var/run/reboot-required`).
- **Apps and deploy keys are being moved off root, project by project.** Done 2026-11-09: **llmsel** (gateway + its two timers) runs as user `llmsel`, deploys as `llmsel` (sudo only for `systemctl restart llmsel`); its nginx and timer-unit install are manual root steps now, listed as a comment in its `deploy.yml`; its key was removed from root. **cheques-psi** (web app, Telegram bot, nightly trigger) runs as user `cheques` with its own deploy key (secret in its repo); unit files and the root-owned `/usr/local/sbin/cheques-backup` (used by root's 03:15 cron) are manual root steps; Chromium for Playwright lives in `/opt/cheques-psi/pw-browsers`. **ergon-search** runs as user `ergon` (deploys from ErgonPartners/ErgonDealEngine, branch `production`, as `ergon`; its deploy excludes the stale lowercase `/opt/ergon/fundraise/`). **ergon-fundraise** runs as user `fundraise` (deploys from ErgonPartners/ErgonFundraisingCRM, branch `main`, as `fundraise`). Fundraise's files live inside `/opt/ergon/Fundraise`, so the `ergon` user owns their parent folder. **career-outreach + eu-track** run as user `crm-app` (sudo only for `systemctl restart career-outreach|eu-track`); the CareerCRM deploy and `sync-wiki.sh` log in as `crm-app`; the career-crm key was removed from root. Its nginx config is no longer deployed automatically — apply `infra/nginx.conf` by hand as root. **Nothing is left running as root.** (Since 2026-11-09 every app has its own user and deploy key; root's `authorized_keys` holds only Pedro's own keys.) **blog-entry** runs as user `blog`, deploys from pilomeida/pathwaygtm-blog-entry as `blog`; it writes `/opt/pathway-wiki`. Pedro's daily 21:00 UTC wiki sync (`~/.local/bin/wiki-backup.sh`, on his computer) logs in as `crm-app` (career wiki) and `blog` (pathway wiki, key `~/.ssh/blog_wiki_sync`) — never root. Hub, recipes, gym and Privatemode already run as their own users. (Odd `gym-app`/`matias` file owners under `/opt` came from rsync copying the GitHub runner's numeric uid; deploys no longer copy owners.)
- **Decision (2026-11-17, Pedro):** no Hetzner server backups or snapshots. The OneDrive backups (§5) are the only copy; rebuilding a lost server means a fresh install, then restoring from them.
- **Monitoring (2026-11-17).** `/usr/local/sbin/vps-health-check`, run every 30 min by `vps-health-check.timer`, checks root disk (>80 %), free memory (<300 MB), failed units (cloud-init ignored), the 13 app services, and each app's own port. It sends a Telegram message only when the set of problems changes (and again every 6 h while still bad), re-checking after 60 s so a deploy restart does not alert; state in `/var/lib/vps-health/`. Every app service has a drop-in `zz-vps-onfailure.conf` (`OnFailure=vps-service-alert@%n.service`) that sends a plain-language alert with the last journal lines (token-like strings masked). **Heartbeat:** if `/etc/vps-heartbeat.url` exists and is non-empty, the health check and the nightly backup ping it (`<url>/fail` on a failed backup). The file exists since 2026-11-17 (root-only), so a server that goes quiet is noticed by Healthchecks.io (period 30 min, grace about 10). Note: the ping is sent only after a fully healthy pass, so a persistent minor problem (say disk at 81 %) also lets Healthchecks.io report "down" in addition to the Telegram alert.
- **systemd sandboxing (2026-11-17).** Every app service, plus the llmsel timers and the cheques nightly trigger, has a drop-in `/etc/systemd/system/<svc>.service.d/zz-sandbox.conf`: the whole system is read-only for the app except the folders in its `ReadWritePaths`, `/home` and `/root` are hidden, `/tmp` is private, all capabilities are dropped, kernel, clock and cgroup changes are blocked, and sockets are limited to unix and IP. `systemd-analyze security` exposure went from 8.3–9.2 to 3.3 (cheques-psi 4.1: it keeps namespaces and its own home writable for Chromium and gunicorn). No syscall filter. **If an app fails with "Read-only file system" or PermissionError after a change that writes somewhere new, add that folder to its `ReadWritePaths`**, then `systemctl daemon-reload && systemctl restart <svc>`. To remove: delete the file, daemon-reload, restart. `recipe-app-backup` (runs as root) is not sandboxed.
- **Fundraise** listens on 127.0.0.1:8001 only (it was 0.0.0.0, blocked by ufw). Its Microsoft email token cache is now its own file, `/opt/ergon/Fundraise/webapp/data/ms_token_cache.json` (the old path under `/opt/ergon/data` belongs to `ergon`; email sync had failed 2026-11-09 → 2026-11-17 for that reason). Lesson: when a service moves to its own user, check every path in its `.env`, not just its folder.
- **Lynis** (2026-11-17): hardening index 61/100, report `/root/lynis-2026-11-17.txt`, summary in `docs/vps-audit-2026-11-17.md`. Applied the same day: the 9 package upgrades (cloudflared 2026.11.0, tunnel restarted), `/etc/sysctl.d/99-hardening.conf` (kernel pointer and dmesg restriction, ptrace scope 1, reverse-path filter, no redirects or source routing, no SUID dumps, no unprivileged BPF; user namespaces and ip_forward untouched), `/etc/modprobe.d/99-disable-rare.conf` (dccp, sctp, rds, tipc), and a sandbox on `recipe-app-backup` (exposure 5.8; it keeps only the capabilities it needs to read other users' files). nginx already had TLS 1.2 and 1.3; HSTS was left to Cloudflare (several nginx blocks set their own `add_header`, so an origin header would apply only partly). The fail2ban `jail.d/sshd.local` already replaces the suggested `jail.local` copy. Rebooted 2026-11-17 18:23 UTC for libc6 (back in about a minute; every service, the tunnel, the sysctl and audit rules and the timers came back by themselves; the cloud-init units fail at every boot and are ignored by the health check).
- **Detection (2026-11-17).** **auditd** records writes to identity files, sudoers, sshd config, root's authorized_keys, systemd units, `/usr/local/{bin,sbin}` and cron (13 rules, keyed `identity sudoers sshd rootkeys systemd localbin cron`; logs capped at 5 × 8 MB). It sends no alerts; read it with `ausearch --input-logs -k identity -ts today -i` (the flag is needed when run over ssh); notes in `/etc/audit/README-vps.txt`. **AIDE** watches only things that rarely change (`/etc`, system binaries, `/usr/local`, `/root/.ssh`; never `/srv`, `/opt`, `/var`, `/home`). `vps-aide-check.timer` runs daily at 06:30 Lisbon and sends one Telegram message per run, only if something changed (what, why it matters, what to do), so an unaccepted change reminds you every morning until `vps-aide-accept`; after each apt run a hook alerts first on changes a package does not explain and re-baselines only if nothing needed attention or the alert was delivered. If you or an upgrade changed a watched file on purpose, run `vps-aide-accept`; otherwise treat the alert as a possible intrusion. Debian's own `dailyaidecheck.timer` is disabled. `vps-backup-alert` passes the bot token to curl on stdin, not on the command line (fixed 2026-11-17 after review). Not yet seen in real use: an apt upgrade through the hook, and a deploy against the audit rules. Rollback: `systemctl disable --now vps-aide-check.timer; rm /etc/apt/apt.conf.d/99vps-aide /etc/systemd/system/vps-aide-check.* /usr/local/sbin/vps-aide-*; apt-get remove --purge -y aide auditd; rm /etc/audit/rules.d/vps.rules`.
- **Known, left alone:** career-outreach voice transcription (`STT_SCRIPT=/root/stt/...`, a 7.5 GB environment under root) cannot run as `crm-app`; no recording was ever stored and the logs show no use, so it was not moved.
- **Failure alerts also cover the timer jobs** (cheques-psi-nightly, both llmsel timers, recipe-app-backup): same `zz-vps-onfailure.conf` drop-in as the services. **Heartbeat is on** (2026-11-17): `/etc/vps-heartbeat.url` holds the Healthchecks.io ping URL (root-only); a healthy 30-min check and the nightly backup ping it. Healthchecks.io period 30 min, grace about 10 min.
- **URGENT open item (2026-11-17): `ergonpartners.eu` does not exist in DNS.** All public resolvers (1.1.1.1, 8.8.8.8, 9.9.9.9) answer NXDOMAIN at the .eu zone, so the domain is expired, suspended or has lost its name servers (`ergonpartners.com` and `ergon-partners.eu` do resolve). Ergon's config uses it for: the Fundraise mailbox (`MS_MAILBOX`), nginx `search.ergonpartners.eu`, and the tunnel ingress for `search.` and `funding.`. Public Ergon apps cannot be reached and mail to that address cannot arrive until the registrant renews or fixes it. Only the registrant can do this (EURid registrar login); not a server fault.
- **Rotating a secret without it touching chat or shell history (2026-11-17).** `ssh -t root@<server> vps-set-secret tunnel` (new Cloudflare tunnel token) or `... vps-set-secret cheques-bot` (new Telegram token for the Cheques Psi bot, from BotFather `/revoke`). The new value is typed at a hidden prompt; the helper checks it first (Telegram `getMe`; tunnel reconnect), restarts the service, says DONE or PROBLEM, and keeps the old file in `/root/*.pre-rotation` for rollback. The tunnel token then lives in `/etc/cloudflared/tunnel.env` (root-only, loaded by the unit) instead of in the world-readable unit file; the dry-run of that unit rewrite was tested on a copy and the helper refuses safely without a terminal. Refreshing the tunnel token in the Cloudflare dashboard takes the tunnel down for about a minute until the helper has run.
- **Done by Pedro 2026-11-17:** Hetzner account two-factor authentication on; Cheques Psi Telegram bot token rotated with `vps-set-secret cheques-bot` (the rollback copy `/root/cheques-config.env.pre-rotation` still holds the old token: delete it once the bot is confirmed answering). **Pending:** Cloudflare tunnel token rotation (`vps-set-secret tunnel`).
- **Gateway spend guard (live 2026-11-17, gateway release 0bc9d0d).** Before `/run` and `/submit` the gateway refuses a Worker that passed EUR 5 for the UTC day or EUR 25 for the month (429 `spend_ceiling_reached`, plain what/why/what-to-do text; the Hub shows it on the Problems page; `spend.blocked` in the gateway journal). Change the ceilings with `LLMSEL_DAILY_CEILING_EUR` / `LLMSEL_MONTHLY_CEILING_EUR` in the `llmsel` unit, or per Worker with its `monthly_budget_usd`. Highest spend seen before it: EU-track about EUR 1.65 a day, Hub about EUR 0.09. Both repos' deploys run their full test suite in GitHub Actions first, then deploy.
- **Decision (2026-11-17, Pedro): no AI fallback for now.** All Hub pairings stay on one model through the gateway; if it is down, calls fail, a problem is recorded and the work is retried later. Revisit (same model on a second supplier, e.g. Privatemode, price unchecked) only if an outage actually hurts.
- **Cloudflare note:** the Cloudflare account holds the zones cdafamily.casa, ergon-partners.eu (with a hyphen), pathwaygtm.com and rutecorreiapsi.pt; the server's Ergon config uses `ergonpartners.eu` (no hyphen), which is the expired domain. Cloudflare's "Overprovisioned Access Policies" hint for `cheques.rutecorreiapsi.pt/healthz` is by design: that route returns only `{"ok":true}` (can be dismissed).
- **Open item:** an outside check of the public URLs (UptimeRobot), skipped by Pedro for now.
- **Not yet seen in real use (2026-11-19): a Cheques Psi nightly registration under the sandbox.** The sandbox was
  tested by hand (writes inside `/opt/cheques-psi/data` work; outside it they fail as read-only), but every nightly
  run since 2026-11-17 had "Pending entries to process: 0", so the real write path has not run. Nothing needs
  watching: a failed `cheques-psi-nightly` sends the Telegram failure alert. If it fails with "Read-only file system"
  or PermissionError, add the folder it wrote to its `ReadWritePaths` (see "systemd sandboxing" above), then
  `systemctl daemon-reload` and re-run it. A test registration is never filed with the government portal to force it.
- **Waiting on Pedro (server, 2026-11-19):** attach Telegram and email alerts to the Healthchecks.io check; confirm
  the Cheques bot answers, then delete `/root/cheques-config.env.pre-rotation`; rotate the Cloudflare tunnel token
  (`vps-set-secret tunnel`); re-buy `ergonpartners.eu` around 2026-12-16 (Hub to-do 14).
