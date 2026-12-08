# Spin Physics v1 — the whole app

Base commit `690d535`, branch `main`. Proposed 2026-12-07. Based on the UI and backend design agreed in conversation
with the user: the mockups in `docs/design/mockups/`, the design system in `docs/design/README.md`, and the product
spec in `docs/spec.md`. The repo is new: there's nothing to break, and there are no breaking changes.
A2–A5 were added at `0c5cb3f`, after the user dropped email for QR-code registration and password sign-in
(Decisions 25–34); `docs/spec.md` already describes the state after A5.
P1 and P2 were added at `480b7fa`, after the user's answers to the open questions (Decisions 35–42);
`docs/spec.md` already describes the state after P2.
G1 was added at `9b46bf9`, after the user's decision on the first admin (Decision 43); `docs/spec.md` already
describes the state after G1.
U1–U3 were added at `50220dd`, after the user approved the "Up for a game?" board, the contact line and migration
`0003` (Decisions 44–52); `docs/spec.md` and the badge paragraph of `docs/design/README.md` already describe the
state after U3.

Run a ticket with `/run-ticket docs/plans/spin-physics-v1.md <ID>` in a fresh session; review tickets marked
`+ review` with `/review-ticket docs/plans/spin-physics-v1.md <ID>` on a stronger model.
`ticket.py status docs/plans/spin-physics-v1.md` shows what's done and what's next.

## Goal

- **Done means:** a Docker image built from a `v*` tag runs the whole app as `docs/spec.md` describes. Players at
  the institute register by scanning a QR code (the table poster or a colleague's invite), sign in with their name
  and a password, record singles matches with a live rating preview, and dispute or withdraw them; badges, not
  emails, tell them about new matches and admins about disputes. Ratings, tiers, awards, semester views and
  statistics come only from replaying the match history. Every page in spec § Pages exists, is mobile first, and
  looks like the mockups. Signed-in players say on an "Up for a game?" board that they want to play today, others
  say they're in, and a "how to reach me" line on the profile tells them how to meet (U1–U3).
- **Confirmed by:** `uv run ruff check . && uv run ruff format --check . && uv run pytest -q` is green; the CI
  workflow is green; with `DEBUG=1`, the seeded app renders every page at 390 px and 1440 px wide. A walkthrough
  works: open the link from `python -m app.cli poster-link`, onboard with a password, `make-admin` yourself, invite
  a second player from `/me`, record a 3–1, see the rating change and the ball burst, dispute as the opponent from
  the badge, void as admin from the Admin badge, and see the ratings go back. `docker build` succeeds and `/healthz`
  answers in the container.
- **Out of scope:** doubles, German, passkeys, email of any kind (sign-in, notices, password recovery), push
  notifications, offline PWA, Postgres or several app instances, rating decay, tournaments, and a JSON API beyond
  the htmx fragments.

## Findings

The work is new. The facts the tickets rely on:

| # | Finding | Evidence | Ticket |
|---|---|---|---|
| 1 | Scaffold only: `pyproject.toml` with FastAPI, uvicorn, Jinja2, SQLAlchemy, pydantic-settings, itsdangerous, python-multipart, tzdata; dev deps pytest and httpx; `package = false` | code | F1 |
| 2 | `uv run` uses Python 3.14.0 and installs FastAPI 0.165.2 and SQLAlchemy 2.1.10. A `VIRTUAL_ENV` warning from pyenv is harmless | reproduced | F1 |
| 3 | Fonts (Fraunces, Instrument Sans, JetBrains Mono), `htmx.min.js` 2.0.11, parrot GIFs and stills, and `paper-grain.png` are already in `app/static/` | reproduced | F2 |
| 4 | `app/static/css/fonts.css` uses absolute `/static/fonts/` URLs, which break under `ROOT_PATH` | code | F2 |
| 5 | Docker is installed, but its daemon wasn't running when this plan was made | reproduced | X1 |
| 6 | Starlette 1.10's `SessionMiddleware` sends the cookie again only when the session was modified (`.venv/lib/python3.14/site-packages/starlette/middleware/sessions.py` 67), so a session doesn't renew by itself; setting `session["pid"]` again on a visit renews it | code | A3 |
| 7 | `argon2-cffi` 25.1.0 and `segno` 1.6.6 install and run on Python 3.14 (`uv run --with`); `svg_inline(omitsize=True, title=…)` gives a `viewBox` SVG with a `<title>`. Neither is a dependency yet | reproduced | A2 |
| 8 | Email reaches into 13 test files; the helper `login(client, email, name)` has 33 callers in 11 of them | reproduced (`git grep`) | A2, A3 |
| 9 | `players.email` sits in an unnamed unique constraint from `0001`; SQLite drops it only by rebuilding the table (`render_as_batch` is on in `migrations/env.py`) | code | A3 |

## Brief

- **Layout:**
  - `app/main.py`: `create_app(settings)`, served with `uvicorn app.main:create_app --factory`.
  - `app/config.py`: `Settings` and `get_settings()`.
  - `app/db.py`: engine, `Base`, `WRITE_LOCK`, `get_db`.
  - `app/models.py`, `app/timeutil.py`, `app/cli.py`.
  - `app/domain/`: pure logic.
  - `app/services/`: database plus domain.
  - `app/web/`: thin routers.
  - `app/templates/`, `app/static/`, `migrations/` (Alembic).
  - `tests/` mirrors `app/`.
- **Layers:**
  - `app/domain/*` imports neither SQLAlchemy nor FastAPI and does no I/O. Its unit tests need no database.
  - Routers call services; services call domain. Templates get plain values and models, never sessions.
- **Source of truth:**
  - Rows in `Match` and `Game` are the only facts that are entered.
  - `services.ledger.rebuild(db, settings)` deletes and rewrites `RatingChange` and `PlayerAward`, and the derived
    columns on `Player` (`rating`, `matches_played`, `wins`, `losses`, `streak`, `best_streak`). It runs inside
    the transaction of every match write.
  - No other code writes those tables or columns.
- **Writes:**
  - Every service that changes data does it under `with WRITE_LOCK, db.begin():`, calls `rebuild` when matches
    changed, and returns plain results.
  - Nothing is emailed (Decision 25).
- **Time:**
  - The database stores naive UTC (`timeutil.utcnow()`).
  - Everything local (display, awards by hour, semesters, "one day") goes through `timeutil.to_local(dt, settings)`
    in `TIMEZONE`.
- **URLs:**
  - Templates build every link with `url_for(...)` and static files with `url_for('static', path=...)`, including
    in `hx-*` attributes. No hard-coded `/…` paths, so a `ROOT_PATH` works.
  - `BASE_URL` (including any sub-path) is used only in the absolute links of QR codes and reset links, and in the
    Origin check.
- **Security:**
  - The session cookie is Starlette `SessionMiddleware`, holding `session["pid"]`; from A3 `get_current_user`
    sets it again on every visit, which renews the cookie (Finding 6).
  - From A3, admins are `Player.is_admin`, read by `deps.is_admin(player)`.
  - Every unsafe method passes the Origin check middleware.
  - `deps.require_user` redirects to sign-in; `deps.require_admin` answers 404.
- **Tests:**
  - `tests/conftest.py` provides `settings` (temporary SQLite file, `DEBUG=true`, `BASE_URL=http://testserver`)
    and `app` (tables from `Base.metadata.create_all`).
  - It also provides `client` (sends `Origin: http://testserver`) and `db`, and `login(client, name, admin=...)`,
    which signs in through the real flow (from A3: poster link, onboarding, password; `mailer` goes in A3).
  - `tests/factories.py` makes players and matches.
- **Accounts (A2–A5):**
  - `app/services/passwords.py` (Argon2id) and `app/services/qr.py` (segno SVG) come in A2.
  - `Token` rows (`tokens`) of kind `poster`, `invite` or `reset`: SHA-256 only, plus the poster's readable token
    (Decision 27). The services live in `app/services/auth.py`.
  - New columns: `Player.password_hash`, `is_admin`, `invited_by_id`; `Match.admin_decided`,
    `opponent_seen_at`. Migration `0002` (A3) adds them all and drops `players.email` and `login_tokens`.
  - `docs/spec.md` already describes the state after P2, so until then it runs ahead of the code; a ticket
    corrects it only where its own part turns out different.
- **Board (U1–U3):**
  - `GamePost` (`game_posts`, one per player) and `GameResponse` (`game_responses`, one per post and player), and
    `Player.contact`, all from migration `0003` (U1).
  - Rules on local time live in the pure `app/domain/board.py`; `app/services/board.py` reads and writes;
    `app/web/board.py` serves `/play` (U2). Ended posts are filtered on every read and deleted by
    `board.purge_expired` (Decision 45). The badge is `queries.Badges.new_responses`.
  - Posts, responses and contact lines reach signed-in players only; `players.anonymise` removes them all.

Done, for every ticket: its Done line holds; its Check passes; `docs/spec.md` and `docs/design/README.md` say what
the code does; its heading is marked done in the ticket's own commit.

## How to execute

1. Checks: `uv run ruff check . && uv run ruff format --check . && uv run pytest -q` (the full suite takes seconds).
   While working, run a subset such as `uv run pytest -q tests/domain -x`. Ignore the pyenv `VIRTUAL_ENV` warning.
2. Migrations: only D1, A3 (`0002`) and U1 (`0003`), each approved by the user, create one. Any other ticket that needs a model
   change stops and asks; it doesn't autogenerate a migration on the side.
3. Rules:
   - Python ≥ 3.12 syntax; type hints on public functions; docstrings on services and domain functions.
   - Dependencies are exactly those in Decision 19. No CDN, no frontend build, no new JS libraries.
   - CSS lives in `app/static/css/app.css`. Inline `style` only for per-item values (widths, colours, delays).
   - Never edit `app/static/js/htmx.min.js`, the fonts or the mockups.
4. UI tickets (F2, F3, A1, W1–W6, A3–A5, U2, U3):
   - Seed a dev database with `DEBUG=1 uv run python -m app.cli seed --reset`.
   - Run `DEBUG=1 uv run uvicorn app.main:create_app --factory --reload`.
   - Look at each new page once at 390 px and once at 1440 px wide (a screenshot or the Chrome DevTools MCP if
     available; otherwise say so in the report).
   - Compare with the mockup the ticket names and with `/_styleguide`.
5. Spec: `docs/spec.md` (behaviour) and `docs/design/README.md` (look). Deviations are written back in the same
   commit.
6. Ticket budget: about 140k tokens of context per ticket session. Split a ticket that would go over it, and say so.
7. Recording: one commit per ticket, subject `<ID>: <what changed>`, which also appends ` — **done**` to the
   ticket's heading. End commit messages with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Order

```
F1 ─ D2 ─ D3 ─ D1 ─ D4 ─ D5 ─ F2 ─ F3 ─ A1 ─ W1 ─ W2 ─ W3 ─ W4 ─ W5 ─ W6 ─ X1 ─ R1 ─ A2 ─ A3 ─ A4 ─ A5 ─ Z1
─ P1 ─ P2 ─ G1 ─ U1 ─ U2 ─ U3
```

D2 and D3 are pure and could run in parallel with each other. Everything from D1 on shares `app/main.py`,
`app/cli.py`, `app/services/queries.py`, `app/static/js/app.js` or the templates, so it runs in sequence.
A2–A5 replace email with QR registration and passwords. They share `app/services/auth.py`, the auth, admin and
settings templates and the tests, so they run in sequence. They are four tickets because dropping `players.email`
in the one migration forces A3 to switch all of sign-in at once: A2 moves the test churn and the new helpers out
first, A4 and A5 add the screens.
P1 (rename and the independent-app wording, both text and config sweeps) runs before P2 (polish), since both
touch `app/main.py`, `tests/web/test_errors.py` and `tests/web/test_auth.py`.
G1 (the admin from the environment) comes last; it touches `app/main.py`, the auth, admin and players services
and their templates, after everything else is done.
U1–U3 (the board) run in sequence after G1: U1 lays the tables and services that U2's pages and U3's contact line
use, and U2 and U3 share `app/services/seed.py`, `app/static/css/app.css`, `docs/design/README.md` and
`tests/test_cli.py`.
The whole plan runs in this order: F1 D2 D3 D1 D4 D5 F2 F3 A1 W1 W2 W3 W4 W5 W6 X1 R1 A2 A3 A4 A5 Z1 P1 P2 G1 U1 U2
U3

## Decisions taken; say if you want otherwise

1. **Semesters only change the view** (proposed): Elo carries on; there's a "this semester" leaderboard (rating
   gained), plus an archive computed from `RatingChange`. Boundaries are 1 Apr / 1 Oct, configurable. Rejected:
   soft resets, which feel punishing in a small group, and a stored archive, which would go stale on rebuild.
2. **Public, read-only pages** (your decision); signing in is only needed to record, dispute or change settings.
3. ~~University domains only~~: superseded by 25; there is no email.
4. **A match counts immediately, with a 48-hour dispute window** (your decision). Rejected: waiting for the opponent
   to confirm, because matches would pile up unconfirmed.
5. **Singles only** (your decision); the match model keeps reporter and opponent, so doubles could come later.
6. **SQLite in WAL mode, one uvicorn worker, a process-wide `WRITE_LOCK`** (your decision). Rejected: Postgres,
   which needs a second container for no gain at this scale.
7. **Server-rendered Jinja with htmx and a little vanilla JS, no build step** (your decision). Rejected: React and
   other SPAs, which would mean Node, an API layer and logic in two places.
8. **Matches are the source of truth, with a full rebuild after every write** (your decision). Rejected: updating
   ratings in place, which breaks on deletes, corrections and back-dated matches.
9. **Ratings are floats**, rounded only for display. Rejected: integers, which pile up rounding drift over a replay.
10. **CSRF protection by `SameSite=Lax` plus an Origin/Referer check** on unsafe methods against the origin of
    `BASE_URL` (and `http://testserver` when `DEBUG` is on). Rejected: tokens in every form and htmx call, which
    is more code for the same protection here.
11. **Signed-cookie sessions**, not a sessions table. Deleting an account makes the old cookie ignored, because
    `get_current_user` skips deleted players. From A3 the cookie lasts a year and renews on every visit (28).
12. ~~Admins come from `ADMIN_EMAILS`~~: superseded by 30 (a stored flag).
13. ~~Mail through SMTP or the log~~: superseded by 25.
14. **Tests build tables with `create_all`**; one test checks that `alembic upgrade head` matches the models.
15. **Avatar SVG pattern and clip path are defined once per page** in a hidden sprite in `base.html`. Rejected:
    ids per avatar, which duplicate across the page and break when the first copy is hidden.
16. **The screens that weren't mocked up are designed in their tickets** (your decision), from the design system;
    the user reviews them in the running app.
17. **The leaderboard toggle is "All time / This semester"**, replacing the mockup's "This month" (follows from 1).
18. **Python 3.14** locally and in the image (`python:3.14-slim`); `requires-python = ">=3.12"`.
19. **Dependencies:** the existing ones plus `alembic` (runtime) and `ruff` (dev); A2 adds `argon2-cffi` and
    `segno` (26, 28). Icons are made once with `uv run --with pillow` and committed. The CLI uses `argparse`.
    Rejected: Typer, WTForms and a charting library; SVG charts come from Jinja macros.
20. **`BASE_URL` includes any sub-path; `ROOT_PATH` is the prefix the proxy strips.** The container serves plain
    HTTP on port 8000 and trusts forwarded headers from `FORWARDED_ALLOW_IPS` (default `*`, because only the
    user's proxy reaches it).
21. **Awards are earned once each and recomputed on every rebuild**, so voiding a match can take an award away.
22. **Admin merge is refused when the two players have played each other**, because those matches would become
    self-matches.
23. **Images are public on GHCR** (your decision), tagged `X.Y.Z`, `X.Y` and `latest`, for linux/amd64 and
    linux/arm64.
24. **The app is called "ITP Open"** (your decision): every user-facing "Spin Physics" goes, and the header shows
    the institute's ITP logo with the O as the orange ball (R1). The rest of the old working name goes in P1
    (Decision 35).
25. **No email at all** (your decision): the magic links, `app/services/mail.py`, the email templates, `SMTP_*`,
    `MAIL_FROM`, `ALLOWED_EMAIL_DOMAINS`, `ADMIN_EMAILS`, `players.email`, `login_tokens` and the email part of
    the privacy page go. One new migration, `0002` (A3), approved by you; nothing is released, so no data moves.
26. **Registration only by QR code** (your decision): the table poster printed from `/admin` (works until an admin
    renews it; renewing stops the old one) or "Invite a colleague" on `/me` (once, 15 minutes, `invited_by`
    stored). Both open `/join?t=…`, then onboarding: name, colour, face, password, and a one-time note that an
    iPhone home-screen app keeps its own cookies. QR codes are SVG from `segno`. Proposed: `GET /join` uses
    nothing up; an invite is used when the player is created; the 15 minutes are checked at the scan only, so a
    slow form doesn't fail; `poster-link` on the CLI lets the first player in.
27. **The poster's token is stored readably** (proposed), in `tokens.plain`, so the poster can be printed again; it
    hangs on a wall anyway. Invites and reset links keep only the SHA-256. Rejected: hash only, where reprinting
    means renewing and kills the posters already up; a token derived from `SECRET_KEY`, which a key rotation
    would change silently.
28. **Sign-in by name and password** (your decision): the name compared like `name_key`, so renaming changes your
    login; 8 or more characters, no class rules; Argon2id with the `argon2-cffi` defaults; failed attempts limited
    in memory per name and per IP; a session of about a year (`SESSION_DAYS=365`) renewed on every visit;
    "Change password" on `/me` asks for the current one. Proposed: at most 256 characters, typed twice at
    onboarding and reset; 5 failures per name and 20 per IP in 15 minutes, successes not counted; one answer for
    an unknown name and a wrong password (names are public anyway).
29. **Forgotten password: an admin's reset link** (your decision): one use, 7 days, hash only; it replaces the
    admin sign-in link, and `login-link <email>` becomes `reset-link <name>`. Proposed: a new link deletes the
    player's older ones, and `/admin` also shows it as a QR code, to scan off the admin's phone.
30. **A stored admin flag** (your decision): `players.is_admin`; the first admin via `make-admin <name>`; admins
    grant and revoke on `/admin`, but not their own rights. Proposed: a merge makes `keep` an admin if `remove`
    was one, since a merge joins two accounts of one person.
31. **Admin decisions are stored** (proposed): `matches.admin_decided`, set by `admin_set_status` and
    `admin_correct`, backfilled in `0002` from today's inference (A3 adds it, A5 uses it). This closes the merge
    edge case the spec listed (a merged admin's decision read as a player's own dispute or withdrawal);
    `is_admin` alone can't, since it says who is an admin now, not who decided then.
32. **Badges instead of notices** (your decision): players see unseen, still disputable matches recorded against
    them, linking to the oldest; admins see open disputes on the Admin link. Proposed: `matches.opponent_seen_at`,
    set when the opponent opens the match page; counted on each page load, no polling. Rejected: a notifications
    table, more than two counts need; seen state in the cookie, which a home-screen app doesn't share.
33. **Merge and deletion stay whole** (your decision): deletion removes the password hash, the admin flag, the
    player's reset links and the unused invites they made; merge moves the tokens `remove` created and the players
    it invited to `keep` (never `keep` inviting itself) and drops `remove`'s reset links.
34. **Seeded players have no password** (proposed); sign in as one with `reset-link`. Rejected: a shared demo
    password, which `seed --force` could put on a real server.
35. **ITP Open everywhere, not only on screen** (your decision): nobody runs the app yet, so P1 renames without a
    migration note: the project `itp-open`, the database file `itp-open.db` (config default, image, `.env.example`,
    README, tests), the compose service `itp-open` and volume `itp-open-data`, the image
    `ghcr.io/<owner>/itp-open`, set in `release.yml` rather than taken from the repository's name, the session
    cookie `itp_open_session`, the OCI labels and stray test values. Kept: the plan's file name, the `app`
    package, the GitHub repository's name (the owner's job) and "spin" where it means a ball's spin. There are no
    logger names today (`git grep getLogger` prints nothing). Rejected: keeping the old internal names, which
    only confuse later.
36. **An independent, community-run app** (your decision): it will run independently of the institute, not on
    its server. Nothing says the institute runs, hosts, provides or answers for the app or its data; the privacy
    page names the operator from `PRIVACY_CONTACT` (default `the players who run this site`) and says the
    institute processes none of the data. The ITP name and logo stay (the tournament pun), and the institute
    still appears as where the players and the table are. Proposed: one muted footer line, "Run by players, not
    by the institute.", because the official logo in the header otherwise suggests an institute service.
37. **The institute's logo rules aren't pursued** (your decision): the logo stays as R1 shipped it.
38. **Changing or resetting a password doesn't sign out other devices** (your decision, confirming 11 and 28): no
    session version column.
39. **The poster's link has no expiry** (your decision, confirming 26): it works until an admin renews it.
40. **A cross-site POST gets the styled 403** (your decision): "Foul serve" from `OriginCheckMiddleware`, plain
    text for htmx and when templates aren't available. Proposed: the middleware takes a `page` callable
    (`main._error_page`) instead of importing from `main` (a cycle), and runs inside `SessionMiddleware`, so a
    signed-in player sees their own header.
41. **Admin forms redirect after success** (your decision for grant and revoke): `POST /admin/admins` and, proposed,
    `POST /admin/merge` answer 303 to `/admin` with a query flag, like `renewed`. Merge's confirmation names only
    `keep`, since `remove` is "Former player" by then. The reset link stays a rendered answer: it is shown once
    and its token must not land in a URL (history, logs, Referer); a reload asks before resending.
42. **Onboarding errors sit on their field** (your decision): `aria-invalid` and `aria-describedby` on the name,
    password or repeat field the error concerns. Proposed: `AuthError` carries a `field`. The match page loads
    its detail once (`_load` uses `db.get`; your decision).
43. **A global admin from the environment** (your decision; answers Question 1): `ADMIN_NAME` and
    `ADMIN_PASSWORD`, optional and set together; one without the other, a name outside the name rules or a
    password under 8 characters is a configuration error at startup, like a missing `SECRET_KEY`. On every start
    the app ensures the account: created if no live player has that `name_key` (admin, orange and happy), else
    that player is made an admin; its password becomes `ADMIN_PASSWORD`, rehashed only when the stored hash doesn't
    verify (or is outdated), so restarts don't churn, and the env password wins every time: editing `.env` and
    restarting changes or recovers it. The server owns the account: no "Change password" on `/me`
    (`POST /me/password` refuses), no reset link (web or CLI), no revoking on `/admin` (shown as fixed), no
    deleting, no merging it away. Proposed: renaming it to another `name_key` is refused with a message to change
    `ADMIN_NAME` (case and spacing may change); merging another account *into* it (`keep`) is allowed; the
    ensuring runs in the app's lifespan in `create_app`, not in `docker/entrypoint.sh`, so it covers
    `uvicorn --factory` in development and the container (where the entrypoint migrates first) and tests that
    enter `TestClient`; a missing `players` table logs a warning and skips it. Rejected: an entrypoint CLI step,
    which dev runs would miss; an account that may drift from `.env`, which would make the env password a
    one-time seed; renaming the env admin freely, which would create a second admin on the next start.
    `make-admin` and the poster link stay as the alternative for the first admin.
44. **An "Up for a game?" board and a "how to reach me" line** (your decision): signed-in players post that they
    want to play today and others say "I'm in"; a player has an optional free-text contact line (about 100
    characters, e.g. an office or a Mattermost handle), edited on `/me`. Posts, responses and the contact line are
    shown to signed-in players only. Nothing is emailed or sent anywhere; "no email anywhere" stays true. Proposed:
    the board is `/play`, a strip on Home, and the badge; one open post per player (`uq_game_posts_player`), "Now" or
    a window today, a note of up to 140 characters; the poster changes or takes it down.
45. **Posts end with their day and are deleted, not kept** (your decision). Proposed mechanics: `ends_at` (naive
    UTC) is the window's end or the next local midnight, computed on the local date in `TIMEZONE`
    (`domain.board.day_end`), so 23- and 25-hour days come out right. Every read filters `ends_at > now`, so nothing
    depends on when rows go. `board.purge_expired` deletes ended posts (responses by cascade): an `EXISTS` read
    first, a write under `WRITE_LOCK` only when something ended; it runs in `deps.get_current_user` on every page and
    at the start of every board write. Rejected: a scheduler or background thread (one worker, and nothing polls);
    purging only on board writes, which could keep a post for days.
46. **The window** (proposed): "Now", or "Later today" with a start (required) and an end (optional; empty means the
    rest of the day). The end must be after the start and still ahead; a start in the past is fine. Times are
    today's local wall times; a time the clocks skip or repeat follows `zoneinfo`'s fold 0, without an error.
    Rejected: posts for other days (the user wants today), a required end (most posts mean "any time today").
47. **Responses** (proposed): unique per post and player, so "I'm in" twice is one row and "Not anymore" without one
    is a no-op. The poster can't respond to their own post (no button; a crafted POST answers 422), since the post
    already says they're in. Responding to an ended or deleted post changes nothing and says "That game is off."
    Changing a post keeps its responses (responders take theirs back if the new time doesn't suit); taking it down
    deletes them. Rejected: clearing responses on every edit, which punishes fixing a typo in the note.
48. **The badge** (proposed): `Badges.new_responses`, the unseen responses on your open post, as a round table-blue
    `.badge-board` in the header at every width, linking to `/play`. Opening `/play` sets `seen_at` (a write only
    when something is unseen, like `matches.mark_seen`); Home's strip doesn't, since it shows only 3 posts. A
    response taken back and given again is new. Rejected: a count on the nav link, which phones don't show.
49. **Pages and navigation** (proposed): `GET /play` needs a sign-in (redirect, like `/me`); Home's strip shows the
    first 3 posts. The top nav (900 px and up, where it is shown) gets "Play" after "Home" for signed-in players;
    the phone tab bar keeps its five places, so phones reach `/play` from Home's strip and the badge. Board forms
    are plain POSTs answering 303 to `/play`, or to `/` for `back=home` (an allow-listed word, never a URL), at
    `#post-<id>`; no htmx partials and no confirm dialog for taking your own post down. A post links to
    `/matches/new?opponent=<id>`: others' posts to the poster, your own to each responder. Rejected: a sixth tab,
    which doesn't fit 390 px; htmx swaps, more code for a page people open for seconds.
50. **Deleted and merged players** (proposed): `players.anonymise` clears `contact` and deletes the player's post
    (its responses by cascade) and their responses elsewhere. Delete and merge share it, so a merge drops
    `remove`'s post and responses instead of moving them to `keep`: moving could give `keep` two posts, make `keep`
    "in" on its own post, or duplicate a response. The foreign keys are `ON DELETE CASCADE` as well, though players
    are never deleted as rows.
51. **The contact line** (your decision; details proposed): `players.contact`, `String(100)`, NULL when empty;
    trimmed, runs of whitespace made one space, at most 100 characters after that; its own form on `/me`
    (`POST /me/contact`). Plain text, escaped, never linked: a link would turn a profile into a place to plant
    phishing URLs, and an office number or `@handle` needs none. Shown on profiles and post cards to signed-in
    viewers only, never in a signed-out page. The admin from the environment may set it.
52. **A normal migration `0003`** (your decision to allow one; proposed to add it rather than edit `0001`/`0002`):
    the upgrade adds a column and two tables without rebuilding anything, so it is the smaller change even though
    nothing is deployed; the downgrade drops them, rebuilding `players` with the foreign-key checks off like `0002`.

## F. Foundation

### F1. Project skeleton: config, database, app factory, Alembic, tests (sonnet) — **done**

- **Touches:** `pyproject.toml`, `uv.lock`, new `app/__init__.py`, new `app/config.py`, new `app/db.py`,
  new `app/timeutil.py`, new `app/models.py`, new `app/main.py`, new `alembic.ini`, new `migrations/env.py`,
  new `migrations/script.py.mako`, new `migrations/versions/.gitkeep`, new `tests/__init__.py`,
  new `tests/conftest.py`, new `tests/test_config.py`, new `tests/test_health.py`.
- **Read:** `docs/spec.md` § Configuration (l. 141).
- **Check:** `uv sync && uv run ruff check . && uv run ruff format --check . && uv run pytest -q`.
- **Done:** `GET /healthz` gives 200 `{"status": "ok"}`. `Settings()` without `SECRET_KEY` and without `DEBUG`
  raises. `DATABASE_URL=sqlite:///./data/check.db uv run alembic current` runs without error. The SQLite pragmas
  are in effect.
- **Risks:** a comma list with spaces and empty items (`" a.de, ,b.de "` gives `["a.de", "b.de"]`), tested by
  `test_domain_list_parsing`. The SQLite parent directory doesn't exist yet (`test_engine_creates_dir`). The pragmas
  apply to every pooled connection (`test_sqlite_pragmas`: `journal_mode` is `wal` and `foreign_keys` is 1).
- **Stop if:** a dependency doesn't install on Python 3.14.

1. `pyproject.toml`:
   - Add `alembic>=1.14` to dependencies and `ruff>=0.8` to dev.
   - Set `requires-python = ">=3.12"`.
   - `[tool.ruff]`: `line-length = 110`; `lint.select = ["E","F","I","UP","B","SIM"]`.
   - `[tool.pytest.ini_options]`: add `pythonpath = ["."]`.
   - Then run `uv sync`.
2. `config.Settings(BaseSettings)`:
   - One field per row of spec § Configuration.
   - Properties `email_domains: list[str]`, `admin_emails: list[str]` (lower-cased), `secure_cookies`
     (`base_url` starts with `https://`), `base_origin` (scheme://host[:port]), `tzinfo` (a `ZoneInfo`), and
     `summer_start` / `winter_start` as `(month, day)`.
   - `secret_key` falls back to `"dev-insecure-key"` only when `debug`; otherwise a missing key raises.
   - `get_settings()` is cached with `lru_cache`.
3. `db.py`:
   - `class Base(DeclarativeBase)`.
   - `make_engine(url)`: creates the parent directory of a file URL and passes `check_same_thread=False`. On
     connect it runs `PRAGMA journal_mode=WAL`, `synchronous=NORMAL`, `foreign_keys=ON` and `busy_timeout=5000`.
   - `WRITE_LOCK = threading.Lock()`.
   - `get_db(request)` yields a session from `request.app.state.sessionmaker`.
4. `timeutil`:
   - `utcnow()`: naive UTC.
   - `to_local(dt, settings) -> datetime`: aware, in local time.
   - `from_local(dt_local, settings)`: naive UTC.
   - `local_today(settings) -> date`.
5. `models.py`: only `from app.db import Base` and a docstring (D1 fills it).
6. `main.create_app(settings: Settings | None = None) -> FastAPI`:
   - Builds `FastAPI(root_path=settings.root_path, docs_url=None, redoc_url=None, openapi_url=None)`.
   - Puts `settings`, `engine`, `sessionmaker` and `templates` (`Jinja2Templates` on `app/templates`) on
     `app.state`.
   - Mounts `/static` as `name="static"`.
   - Adds `SessionMiddleware` with `session_cookie="spin_session"`, `max_age=SESSION_DAYS*86400`,
     `same_site="lax"` and `https_only=settings.secure_cookies`.
   - `GET /healthz` runs `SELECT 1`.
7. Alembic:
   - `alembic.ini` has `script_location = migrations`.
   - `env.py` takes the URL from `get_settings().database_url`, sets `target_metadata = Base.metadata` after
     `import app.models`, and uses `render_as_batch=True`.
8. `tests/conftest.py`: the `settings`, `app`, `client` and `db` fixtures as in the Brief.

## D. Domain and data

### D2. Pure rating, tiers, scores and semesters (sonnet + review) — **done**

- **Touches:** new `app/domain/__init__.py`, new `app/domain/elo.py`, new `app/domain/tiers.py`,
  new `app/domain/scores.py`, new `app/domain/semesters.py`, new `tests/domain/__init__.py`,
  new `tests/domain/test_elo.py`, new `tests/domain/test_tiers.py`, new `tests/domain/test_scores.py`,
  new `tests/domain/test_semesters.py`.
- **Read:** `docs/spec.md` § Matches (l. 28), § Ratings (l. 44), § Tiers (l. 61), § Semesters (l. 73).
- **Check:** `uv run pytest -q tests/domain`, then the full check.
- **Done:** every rule in those spec sections has a test with hand-computed numbers; `app/domain` imports nothing
  from `sqlalchemy`, `fastapi` or `app.db` (`test_domain_is_pure` greps the sources).
- **Risks:** deuce games (`12–10` valid; `13–10`, `11–10` and `14–11` invalid), tested by
  `test_validate_game_deuce`. A game after the match was decided (best of 3, games 11–5 11–5 11–5), tested by
  `test_game_after_decision`. January belongs to the previous year's winter (2027-01-15 is `2026W`,
  "WiSe 26/27"), tested by `test_winter_spans_year`. Rating exactly on a tier floor (1150 is Junior Professor),
  tested by `test_tier_floor_inclusive`.
- **Stop if:** a rule in the spec is ambiguous enough that two readings give different numbers.

1. `elo`:
   - `START = 1000.0`, `PROVISIONAL_MATCHES = 5`.
   - `expected(ra, rb) -> float`; `k_factor(matches_before: int) -> int` (40 below 10, else 24);
     `margin(games_w, games_l) -> float`.
   - `deltas(r_w, r_l, n_w, n_l, games_w, games_l) -> tuple[float, float]` returns (winner Δ ≥ 0, loser Δ ≤ 0).
     Example: 1000 vs 1000, both new, 3–1 gives (+23.0, −23.0).
2. `tiers`:
   - Frozen `Tier(name, floor)`, and `TIERS` from Bachelor (floor `-inf`) to Nobel Laureate.
   - `tier_for(r)`, `next_tier(r) -> Tier | None`.
   - `progress(r) -> Progress(tier, next, points_to_next, fraction)`, where `fraction` is 0..1 within the tier.
3. `scores`:
   - Frozen `GameScore(a, b)` and `ScoreError(ValueError)`.
   - `validate_game(g) -> None` raises with a user-facing message such as "11–10 isn't finished: win by 2".
   - `validate_detailed(best_of, games) -> MatchScore(games_a, games_b)`, and
     `validate_quick(best_of, games_a, games_b) -> MatchScore`.
4. `semesters`:
   - Frozen `Semester(key, label, start, end)`, where `start` is inclusive, `end` exclusive, both local `date`s.
   - `semester_for(d, summer_start, winter_start)`, `from_key(key, ...)`, `previous(sem, ...)`.
   - `utc_bounds(sem, tz) -> (start_utc, end_utc)` as naive UTC datetimes.

### D3. Pure awards engine (sonnet + review) — **done**

- **Touches:** new `app/domain/awards.py`, new `tests/domain/test_awards.py`.
- **Read:** `docs/spec.md` § Awards (l. 88).
- **Check:** `uv run pytest -q tests/domain/test_awards.py`, then the full check.
- **Done:** each of the 18 awards has a test that earns it and one that just misses it; a second qualifying match
  doesn't award it again; quick-entry matches never earn `perfect_vacuum`, `superposition` or `phase_transition`.
- **Risks:** a streak broken by a loss resets (`test_five_sigma_reset`). `noether` at 5–5 counts but 5–4 doesn't
  (`test_noether`). `brownian_motion` counts by local date across midnight UTC (`test_brownian_local_day`).
  `dark_matter` at 20:00 counts but 19:59 doesn't (`test_dark_matter_boundary`).

1. A frozen `Award(code, symbol, name, rarity, description)` and `AWARDS: tuple[Award, ...]` in the spec's order.
   `BY_CODE` maps code to award. `RARITY_ORDER = {"gold": 0, "blue": 1, "paper": 2}`.
2. Frozen `MatchFacts`, seen from one player's side:
   - `player_id`, `opponent_id`, `won`, `played_local` (aware datetime), `best_of`, `detailed`.
   - `games: tuple[tuple[int, int], ...]` as (own points, opponent points); empty for quick entry.
   - `rating_before`, `opponent_rating_before`, `rating_after`.
3. `AwardTracker`:
   - Keeps one `PlayerHistory` per player: results, a `Counter` of opponents, head-to-head wins and losses, matches
     per local day, and the codes already earned.
   - `observe(facts) -> list[str]` updates the history first, then returns the codes newly earned, in `AWARDS`
     order.
   - Each rule is a small function `(h, f) -> bool` in a `RULES: dict[str, Callable]` that covers every code;
     `test_rules_cover_all_awards` checks this.

### D1. Models and the first migration (sonnet + review) — **done**

- **Touches:** `app/models.py`, new `migrations/versions/0001_initial.py`, new `tests/test_models.py`,
  new `tests/test_migrations.py`, new `tests/factories.py`.
- **Read:** `docs/spec.md` § Players and sign-in (l. 6), § Matches (l. 28).
- **Check:** `uv run pytest -q tests/test_models.py tests/test_migrations.py`, then the full check.
- **Done:** `alembic upgrade head` on an empty file, compared with `Base.metadata`, shows no differences
  (`compare_metadata` is empty). The constraints reject a self-match, `best_of=2` and an unknown status.
- **Risks:** a deleted match cascades to its games and derived rows (`test_match_delete_cascades`). Two players
  whose names differ only in case can't both exist (`test_name_key_unique`). An anonymised player has a NULL email
  and still passes the unique constraint (`test_two_anonymised_players`).

1. `Player`:
   - `id`; `email` (String(254), unique, nullable); `display_name` (String(24)); `name_key` (String(24), unique,
     lower-cased name); `avatar_color` and `avatar_face` (String(10)).
   - `created_at`, `last_login_at`, `deleted_at`.
   - Derived columns: `rating` (Float, default 1000), `matches_played`, `wins`, `losses`, `streak` (+n for wins,
     −n for losses), `best_streak`.
   - Property `is_deleted`.
2. `LoginToken`: `id`, `token_hash` (String(64), unique), `email`, `created_at`, `expires_at`, `used_at`, and
   `created_by_id` (FK to Player, nullable).
3. `Match`:
   - `id`, `reporter_id`, `opponent_id`, `best_of`, `reporter_games`, `opponent_games`, `detailed`.
   - `played_at` (indexed), `created_at`, `status` (`active` | `disputed` | `void`, indexed), `status_changed_at`,
     `dispute_reason` (Text), `status_changed_by_id`.
   - Check constraints: reporter ≠ opponent; `best_of` in (1, 3, 5); valid status.
   - Relationship `games` ordered by `number`, with cascade delete.
   - Helpers `winner_id`, `loser_id`, `games_for(player_id) -> tuple[int, int]`.
4. `Game`: `id`, `match_id` (FK, `ondelete=CASCADE`), `number`, `reporter_points`, `opponent_points`; unique on
   (`match_id`, `number`).
5. `RatingChange`: `id`, `match_id` (cascade), `player_id`, `rating_before`, `rating_after`, `k`, `won`,
   `played_at`; unique on (`match_id`, `player_id`); index on (`player_id`, `played_at`).
6. `PlayerAward`: `id`, `player_id`, `code`, `match_id` (cascade), `earned_at`; unique on (`player_id`, `code`).
7. Autogenerate `0001_initial`, read it, and fix it by hand where autogenerate misses things.
8. `tests/factories.py`:
   - `make_player(db, name, email=None, color="orange", face="happy")`.
   - `make_match(db, a, b, games=[(11, 5), ...] | quick=(2, 0), best_of=3, played_at=..., status="active")`.
     Both flush only.

### D4. Ledger rebuild (sonnet + review) — **done**

- **Touches:** new `app/services/__init__.py`, new `app/services/ledger.py`, new `tests/services/__init__.py`,
  new `tests/services/test_ledger.py`.
- **Read:** `docs/spec.md` § Ratings (l. 44), § Awards (l. 88).
- **Check:** `uv run pytest -q tests/services/test_ledger.py`, then the full check.
- **Done:** after `rebuild`, every player's `rating` equals `1000 + Σ Δ` over their rating changes. Running
  `rebuild` twice gives identical rows. 2000 seeded matches rebuild in under 3 s.
- **Risks:**
  - A back-dated match inserted before existing ones changes later ratings (`test_backdated_reorders`).
  - Disputed and void matches don't count, and making one active again restores the same numbers
    (`test_void_and_reinstate_roundtrip`).
  - Equal `played_at` values are ordered by id (`test_tie_order`).
  - An anonymised player's matches still count (`test_deleted_player_counts`).

1. `rebuild(db: Session, settings: Settings) -> None`, run inside the caller's transaction with no commit:
   1. Delete all `RatingChange` and `PlayerAward` rows, and reset the derived player columns.
   2. Load the active matches with their games in one query (`selectinload`), ordered by (`played_at`, `id`).
   3. Per match: take both players' current ratings and match counts, compute `elo.deltas`, and add two
      `RatingChange` rows.
   4. Build two `MatchFacts` (local time from `timeutil`), pass them to `AwardTracker.observe`, and add
      `PlayerAward` rows.
   5. Update the counters and streaks in memory, and write the players once at the end.
2. Use `db.add_all` and a single flush. No per-row queries inside the loop.

### D5. Match service, preview and the CLI (sonnet + review) — **done**

- **Touches:** new `app/services/matches.py`, new `app/services/seed.py`, new `app/cli.py`,
  new `app/__main__.py`, new `tests/services/test_matches.py`, new `tests/test_cli.py`.
- **Read:** `docs/spec.md` § Matches (l. 28).
- **Check:** `uv run pytest -q tests/services tests/test_cli.py`, then the full check.
- **Done:**
  - Every function below has tests for its allowed and refused cases.
  - `DEBUG=1 uv run python -m app.cli seed --reset` creates 14 players and about 300 matches over 120 days in
    `./data/spin.db`.
  - `uv run python -m app.cli rebuild` prints the number of matches replayed.
- **Risks:**
  - `played_at` 7 days + 1 minute ago is refused, and so is 1 minute in the future (`test_played_at_window`).
  - A dispute at 48 h + 1 s is refused (`test_dispute_window`).
  - A third player can neither dispute nor withdraw (`test_not_participant`).
  - `seed` without `DEBUG` or `--force` refuses (`test_seed_guard`).

1. `MatchError(ValueError)` with a user-facing message. Every write below runs as
   `with WRITE_LOCK, db.begin():` → change → `ledger.rebuild` → return.
2. Writes:
   - `record_match(db, settings, reporter, opponent_id, best_of, *, games=None, quick=None, played_local=None)
     -> Match`.
   - `withdraw(db, settings, match, actor)`: only the reporter, within 48 h of `created_at`, from `active` or
     `disputed`; the match becomes `void`.
   - `dispute(db, settings, match, actor, reason)`: only the opponent, within 48 h, from `active`; the reason
     is 1–500 characters.
   - `admin_set_status(db, settings, match, admin, status)` to `active` or `void`.
   - `admin_correct(db, settings, match, admin, best_of, *, games=None, quick=None, played_local=None)`: no date
     window.
3. Read-only helpers:
   - `can_withdraw(match, player, now)` and `can_dispute(match, player, now)`.
   - `preview(db, reporter, opponent, best_of, own_games, opp_games) -> Preview`, which returns ratings before
     and after for both players and their tiers before and after. It uses the cached ratings and writes nothing.
4. `seed.py`:
   - A deterministic generator (`random.Random(seed)`) with names like "Mateo R." and "Lena K.". Hidden
     strengths drive the score distributions.
   - 30 % of matches are quick entry, 2 are disputed and 1 is void.
   - `--reset` drops and recreates all tables.
5. `app/cli.py` uses argparse subcommands `seed [--reset] [--players 14] [--matches 300] [--seed 7] [--force]`
   and `rebuild`. Run it as `python -m app.cli`; `app/__main__.py` forwards to it.

## Design system

### F2. Tokens, base template and templating (sonnet + review) — **done**

- **Touches:** `app/static/css/fonts.css`, new `app/static/css/app.css`, new `app/templates/base.html`,
  new `app/web/__init__.py`, new `app/web/templating.py`, new `app/web/pages.py`,
  new `app/templates/dev/styleguide.html`, `app/main.py`, new `tests/web/__init__.py`,
  new `tests/web/test_base.py`.
- **Read:** `docs/design/README.md` (all). The shared CSS in `docs/design/mockups/MobileHome.dc.html` (l. 10–27),
  its header (l. 30–36) and tab bar (l. 123–129); the nav in `docs/design/mockups/Main.dc.html` (l. 31–40).
- **Check:** `uv run pytest -q tests/web/test_base.py`, then the full check.
- **Done:**
  - `/_styleguide` (DEBUG only; otherwise 404) renders `base.html` with the tokens, buttons, a card with `.ds`,
    a panel, a segmented control and the form fields.
  - At 390 px it matches the mockup's header, cards and tab bar; at 1440 px it shows the top nav, and the tab bar
    is gone.
- **Risks:**
  - Links must respect `ROOT_PATH` (`test_root_path_links`: with `ROOT_PATH=/pp`, the stylesheet href starts
    with `/pp/static/`).
  - Reduced motion: every `@keyframes` use sits inside `prefers-reduced-motion: no-preference`
    (`test_css_motion_guard` parses `app.css`).
  - The sprite ids appear once per page (`test_sprite_ids_unique`).

1. `fonts.css`: change the URLs to `../fonts/…`.
2. `app.css`:
   - Tokens as custom properties; base styles (paper and grain, fonts); `.ht`, `.ds`, `.shade`.
   - Components: `.card`, `.panel`, `.btn` and `.btn-primary` (dotted shadow, squish on `:active`), `.chip`,
     `.seg`, `.stepper`, `.tag`, `.section-h`, `.list-row`, `.counters`, `.tabbar`, `.topnav`, `.tier-ladder`,
     `.flash`, `.field`.
   - Layout is mobile first; ≥ 900 px gives a 1180 px container.
   - `@view-transition { navigation: auto; }` only under `no-preference`.
3. `base.html`:
   - The hidden SVG sprite (`dots-5`, `dots-6`, `dots-7` patterns; `av-clip`).
   - A skip link; the header with logo and wordmark, and the profile avatar or "Sign in".
   - The desktop nav (Home, Leaderboard, Stats, Awards, "Record match").
   - Flash messages, `{% block content %}`, a footer (About, Privacy, Archive), and the mobile tab bar with the
     record button.
   - Blocks `title` and `head`; it loads `fonts.css`, `app.css`, and `htmx.min.js` and `app.js` with `defer`.
   - Until F3, the logo and profile spots hold a plain orange circle.
4. `templating.py`:
   - `setup_templates(templates, settings)` adds the filters `rating` (rounded int), `signed` (+18 / −18 with a
     real minus sign), `local_dt`, `ago` and `semester_label`.
   - Globals: `settings`, `tiers`, `awards`.
   - A context hook supplies `current_user` and `is_admin` from `request.state` (A1 sets them; default `None`).
5. `pages.py`: a router with `GET /_styleguide` (404 unless `DEBUG`), included by `create_app`.

### F3. Avatar and UI macros, app.js (sonnet + review) — **done**

- **Touches:** new `app/templates/macros/avatar.html`, new `app/templates/macros/ui.html`,
  new `app/static/js/app.js`, `app/templates/base.html`, `app/templates/dev/styleguide.html`,
  `app/static/css/app.css`, new `tests/web/test_macros.py`.
- **Read:** `docs/design/README.md` § Tokens (l. 18) and § Patterns (l. 47); `docs/design/mockups/Avatar.dc.html`
  (all); the sparkline and coins in `docs/design/mockups/MobileLeaderboard.dc.html` (l. 40–77).
- **Check:** `uv run pytest -q tests/web/test_macros.py`, then the full check.
- **Done:** `/_styleguide` also shows all 8×8 avatars, a sparkline, a coin of each rarity, tier badges, a
  callout and a count-up; the header uses real avatars. The avatars match `Avatar.dc.html` at 30, 48 and 96 px.
- **Risks:**
  - A hidden first avatar mustn't break the others: avatars reference only the sprite in `base.html`, never their
    own ids (`test_avatar_has_no_ids`).
  - `sparkline` with 0, 1 or all-equal values renders without dividing by zero (`test_sparkline_degenerate`).
  - A deleted player renders as cream and sleepy, with the label "Former player" (`test_deleted_player_avatar`).

1. `macros/avatar.html`:
   - `avatar(color, face, size=36, delay="0s", label="")`, ported from `Avatar.dc.html`.
   - `player_avatar(player, size)`: a deleted player gets cream and sleepy.
2. `macros/ui.html`: `sparkline(values, w, h)` (polyline with halftone area), `coin(award, size)`,
   `tier_badge(tier)`, `delta(x)`, `callout(before, after)`, `section_heading(text, link=None)`.
3. `app.js`, about 120 lines with no dependencies:
   - Parrot pause: `[data-pause]` swaps `img[data-still]`; under reduced motion it starts paused.
   - `[data-countup]`; random blink delays.
   - `button[data-confirm]` opens the `<dialog>` it names.
   - Re-initialise after `htmx:afterSwap`.

## A. Sign-in

### A1. Magic-link sign-in, onboarding, sessions, Origin check, mail (sonnet + review) — **done**

- **Touches:**
  - Services: new `app/services/mail.py`, new `app/services/auth.py`.
  - Web: new `app/web/deps.py`, new `app/web/auth.py`.
  - Templates: new `app/templates/auth/login.html`, new `app/templates/auth/sent.html`,
    new `app/templates/auth/confirm.html`, new `app/templates/auth/welcome.html`,
    new `app/templates/emails/login.txt`.
  - Edited: `app/main.py`, `app/cli.py`, `tests/conftest.py`.
  - Tests: new `tests/web/test_auth.py`, new `tests/services/test_auth.py`, new `tests/services/test_mail.py`.
- **Read:** `docs/spec.md` § Players and sign-in (l. 6).
- **Check:** `uv run pytest -q tests/web/test_auth.py tests/services/test_auth.py tests/services/test_mail.py`,
  then the full check.
- **Done:**
  - The whole flow works in tests: request a link, the `FakeMailer` gets it, GET the confirm page, POST it,
    onboard, and the session is set.
  - `uv run python -m app.cli login-link a@uni-heidelberg.de` prints a working link.
  - With no SMTP configured, the link appears in the log.
- **Risks:**
  - A token is used once, and a second POST fails (`test_token_single_use`). GET doesn't use it up
    (`test_get_does_not_consume`). An expired token is refused (`test_token_expired`).
  - `x@evil-uni-heidelberg.de` is refused, while `x@thphys.uni-heidelberg.de` is accepted (`test_domain_match`).
  - Open redirect: `next=//evil.com` and `next=https://evil.com` fall back to `/` (`test_next_param_safe`).
  - A POST without Origin or Referer, or from another origin, gets 403 (`test_origin_check`).
  - The fourth link request within 15 min is limited (`test_rate_limit`), and the response doesn't reveal whether
    the account exists.

1. `mail.py`: a `Mailer` protocol `send(to, subject, body)`, `SmtpMailer` (`starttls`, `ssl` or `none`; 15 s
   timeout), `LogMailer`, and `make_mailer(settings)`; `create_app` sets `app.state.mailer`.
2. `app/services/auth.py`:
   - `normalize_email` and `email_allowed(email, domains)`.
   - `RateLimiter(limit, window_s, clock)` stored on `app.state`.
   - `create_token(db, email, ttl, created_by=None) -> str` stores only the SHA-256.
   - `consume_token(db, raw) -> str | None`, `login_url(settings, raw)`, and
     `onboard(db, email, name, color, face) -> Player` (validates the name and checks uniqueness via `name_key`).
   - Every write here (`create_token`, `consume_token`, `onboard`) runs in `with app.db.write(db):`, which holds
     `WRITE_LOCK`, commits a read the router already began and opens the transaction; no hand-rolled
     `with WRITE_LOCK, db.begin():`.
3. `deps.py`:
   - `get_current_user`, also stored on `request.state.user`.
   - `require_user` raises a 303 to `auth/login?next=…`; `require_admin` gives 404; `is_admin(player, settings)`.
   - `OriginCheckMiddleware` (Decision 10).
4. Routes:
   - `GET`/`POST` `/auth/login`, `GET /auth/sent`, and `GET`/`POST` `/auth/confirm`.
   - `GET`/`POST` `/auth/welcome`, with a colour radio row, a face grid that re-renders in the chosen colour via
     `hx-get /auth/faces?color=`, and a big avatar preview.
   - `POST /auth/logout`.
5. `sent.html` shows an envelope drawn in the industrial style with a small fly-in animation (with a
   reduced-motion fallback).
6. CLI: `login-link EMAIL [--days 7]` skips the domain check and prints the URL.
7. `conftest.py` adds the `mailer` fixture (a `FakeMailer` on `app.state`) and `login(client, email, name=...)`,
   which runs the real flow and returns the `Player`.

### A2. Groundwork: no notice emails, tests sign in by name, password and QR helpers (sonnet + review) — **done**

- **Touches:**
  - Notices out: `app/web/matches.py` (`create` 202–225, `dispute` 331–353; `_email_opponent` 228–252,
    `_match_url` 255–257 and `_games_text` 260–271 removed); `app/templates/emails/match_recorded.txt` and
    `app/templates/emails/dispute.txt` deleted.
  - Helpers: new `app/services/passwords.py`, new `app/services/qr.py`, `app/services/auth.py` (`RateLimiter`
    65–88), `pyproject.toml`, `uv.lock`.
  - Tests: `tests/conftest.py` (`login` 87–112), the 11 files that call `login` (`git grep -n "login(" tests`),
    `tests/web/test_matches.py` (258–277, 339–374), `tests/web/test_brand.py` (`test_no_old_name_in_emails` 49),
    `tests/services/test_auth.py`, new `tests/services/test_passwords.py`, new `tests/services/test_qr.py`.
- **Read:** `docs/spec.md` § Players and sign-in, the Passwords bullet (l. 34), and § Matches, the badge bullet
  (l. 102); Decisions 25, 26 and 28.
- **Check:** `uv run pytest -q tests/services/test_passwords.py tests/services/test_qr.py
  tests/services/test_auth.py tests/web/test_matches.py tests/web/test_brand.py`, then the full check.
- **Done:**
  - Recording or disputing a match sends nothing: `git grep -n -i "mail" -- app/web/matches.py` prints nothing,
    and only `login.txt` is left in `app/templates/emails/`.
  - Tests sign in with `login(client, "Ada")`, admins with `admin=True`: `git grep -n -E 'login\([a-z_]+,
    ([A-Z_]+[,)]|"[^"]*@)' tests` prints only lines of `tests/web/test_auth.py` (19 others today).
  - `passwords.hash_password("correct horse")` starts with `$argon2id$`; `qr.qr_svg(url, "Join")` starts with
    `<svg viewBox=` and holds `<title>Join</title>`.
  - The full suite stays green and about as fast as now (16 s), thanks to the cheap test hasher.
- **Risks:**
  - A wrong password, `None` and a string that isn't an Argon2 hash all give `False`, never an exception
    (`test_verify_wrong_none_and_garbage`).
  - 7 and 257 characters are refused, 8 and 256 accepted, and spaces are kept as typed (`test_password_length`).
  - `blocked` adds no hit, and old hits still drop out of the window (`test_rate_limiter_blocked_does_not_count`).
  - A test still reads an email that A2 stopped sending (`test_dispute_sets_status_and_shows_reason` keeps the
    old test's non-mail asserts).
- **Stop if:** `uv add` can't resolve either package for Python 3.14, or some test needs an email other than the
  sign-in link.

This takes out of A3 everything that doesn't need the new schema, so the switch fits one session: the two notice
emails go (A5's badges replace them), the tests stop naming emails, and the helpers A3 builds on arrive tested.

1. `uv add argon2-cffi segno` (Finding 7), and commit `uv.lock`.
2. `app/services/passwords.py`: `PASSWORD_MIN, PASSWORD_MAX = 8, 256`; `class PasswordError(ValueError)`;
   module-level `HASHER = PasswordHasher()` (Argon2id defaults), read at call time so tests can swap it.
   - `check_new(password: str) -> str` raises `PasswordError(f"Use {PASSWORD_MIN} to {PASSWORD_MAX}
     characters.")` and otherwise returns the password unchanged (no trimming, no class rules).
   - `hash_password(password) -> str`; `verify(hash_: str | None, password: str) -> bool` (False for `None`,
     `VerifyMismatchError`, `VerificationError` and `InvalidHashError`); `needs_rehash(hash_) -> bool`.
3. `app/services/qr.py`: `qr_svg(data: str, title: str) -> Markup` returns `segno.make(data, error="m")
   .svg_inline(omitsize=True, dark="#1b2433", light="#ffffff", border=4, title=title)`: a `viewBox` and no
   size, so CSS sizes it; the white quiet zone keeps it scannable on the paper background.
4. `RateLimiter.blocked(key) -> bool`: under the lock, drop expired hits, then whether `key` has `limit` hits;
   it adds none.
5. Remove the notice emails from `app/web/matches.py` (the helpers, the `BackgroundTasks` parameters, the `mail`
   import) and delete their two templates. `app/services/mail.py` and the sign-in email stay until A3.
6. `tests/conftest.py`:
   - `login(client, name, *, admin=False, email=None, color="orange", face="happy") -> Player`. `email`
     defaults to the name lower-cased, spaces as dots, `@uni-heidelberg.de`; `admin=True` appends it to
     `client.app.state.settings.admin_emails_raw` (A3 sets `is_admin` instead, so callers don't change again).
     The player is looked up by `name_key`.
   - An autouse fixture swaps `passwords.HASHER` for `PasswordHasher(time_cost=1, memory_cost=8,
     parallelism=1)`.
   - Rewrite every caller, including helpers such as `second_client` in `tests/web/test_matches.py`:
     `login(client, ADA, "Ada")` becomes `login(client, "Ada")`; the admin fixtures use `admin=True` instead of
     setting `admin_emails_raw`; `tests/web/test_auth.py` passes its addresses as `email=`.
7. Tests: delete `test_opponent_email_with_link` and `test_no_email_for_account_without_address`; turn
   `test_dispute_emails_admins` into `test_dispute_sets_status_and_shows_reason`; drop the mailer from
   `test_dispute_needs_a_reason`; `test_no_old_name_in_emails` checks only the sign-in email.

### A3. The switch: name-and-password sign-in, join links, stored admins, email gone (sonnet + review) — **done**

- **Touches:**
  - Schema: `app/models.py` (`Player` 25–50, `LoginToken` 53–64 becomes `Token`, `Match` 67–95), new
    `migrations/versions/0002_accounts.py`, `tests/test_migrations.py`.
  - Sign-in: `app/services/auth.py` (rewritten), `app/web/auth.py` (rewritten), `app/web/deps.py` (`is_admin`
    19–21, `get_current_user` 24–37, `require_admin` 71–75), `app/main.py` (18–19, 89–91), `app/config.py`
    (33–41, 45, 57–65), `app/templates/auth/login.html`, `app/templates/auth/welcome.html`, new
    `app/templates/auth/join_invalid.html`, `docs/design/README.md` (§ Sign-in pages l. 198, § Admin l. 110).
    Deleted: `app/services/mail.py`, `app/templates/emails/login.txt`, `app/templates/auth/sent.html`,
    `app/templates/auth/confirm.html`, `tests/services/test_mail.py`.
  - Former email users: `app/services/matches.py` (316–318), `app/web/matches.py` (304), `app/services/players.py`
    (43–68), `app/services/admin.py` (25–54 out, `merge_players` 57–95), `app/web/admin.py` (150–158 out),
    `app/templates/admin/index.html` (93–116 out), `app/templates/players/settings.html` (38, 48–54),
    `app/templates/privacy.html`, `app/services/seed.py` (88, 97), `app/cli.py` (51–54, 94–109), `.env.example`.
  - Tests: `tests/conftest.py`, `tests/factories.py`, both `test_auth.py`, and the email asserts in the files
    `git grep -l -i email tests` lists.
- **Read:** `docs/spec.md` § Players and sign-in (l. 6–86), § Configuration (l. 268), § Command line (l. 288),
  the Privacy row of § Pages (l. 220); Decisions 25–28, 30, 33 and 34.
- **Check:** `uv run pytest -q tests/test_migrations.py tests/services/test_auth.py tests/web/test_auth.py
  tests/web/test_admin.py tests/web/test_players.py`, then the full check.
- **Done:** `git grep -n -i -E "e-?mail|smtp|mailer|login.?token" -- app .env.example` prints nothing. In the
  tests, `poster_token`'s join link leads through `/join` and `/auth/welcome` to a signed-in player, who signs
  out and back in with name and password; `is_admin` alone opens `/admin`. Upgrade and downgrade still work.
- **Risks:**
  - `" ADA  "` signs Ada in; an unknown name and a wrong password get the same 422; the 6th failure for a name
    in 15 minutes is 429 even with the right password (`test_login_name_ignores_case_and_spaces`,
    `test_login_failure_answer_is_the_same`, `test_failed_logins_limited_per_name`, `…_per_ip`).
  - An invite works once and not after 15 minutes; `GET /join` uses nothing; a poster renewed between scan and
    submit refuses (`test_invite_single_use`, `test_invite_expired`, `test_join_get_does_not_consume`,
    `test_renewed_poster_refused`).
  - A signed-in GET re-sends the cookie with `Max-Age=31536000` (`test_session_renewed_on_visit`).
  - Merge and delete (`test_merge_moves_every_reference` extended, `test_merge_clears_self_invite`,
    `test_merge_keeps_admin_rights`, `test_delete_removes_password_and_tokens`); the backfill
    (`test_0002_backfills_admin_decided`: at `0001`, one admin-voided and one withdrawn match).
- **Stop if:** batch mode can't drop `players.email` with its constraint, or the budget runs out before step 8.

1. Models (all of `0002`, some used only from A4 and A5). `Player`: no `email`; `password_hash` String(255)
   nullable; `is_admin` Boolean, `default=False`, `server_default=false()`; `invited_by_id` FK nullable.
   `Token` (`tokens`): `kind` String(10) with `CheckConstraint("kind IN ('poster', 'invite', 'reset')",
   name="ck_tokens_kind")`, `token_hash` String(64) unique, `plain` String(64) nullable (poster only),
   `player_id` and `created_by_id` FKs nullable, `created_at`, `expires_at` nullable (poster: none), `used_at`.
   `Match`: `admin_decided` (like `is_admin`) and `opponent_seen_at` DateTime nullable.
2. `0002_accounts.py`: `batch_alter_table("players")` drops `email` (pass a `naming_convention` if the unnamed
   unique constraint stays) and adds the columns; drop `login_tokens`, create `tokens`; add the match columns and
   fill `admin_decided` with one `UPDATE` that mirrors `decided_by_admin` (`app/services/matches.py` 56–66).
   Downgrade reverses it (`email` back, nullable and unique; an empty `login_tokens`).
3. `app/services/auth.py` loses the email and link-token functions and gains `FAILS_PER_NAME, FAILS_PER_IP,
   FAIL_WINDOW_S = 5, 20, 900`, `INVITE_TTL = timedelta(minutes=15)`, `JOIN_PENDING_S = 3600`, and:
   - `name_key(name)` (`" ".join(name.split()).lower()`); `find_by_name(db, name)` (live players only);
     `authenticate(db, name, password) -> Player | None`, which on success rehashes when `needs_rehash` and
     stamps `last_login_at` in one `write(db)`.
   - `poster_token(db, created_by=None) -> str` (the poster's `plain`, created if none), `renew_poster(db,
     created_by=None) -> str` (deletes poster rows, makes one), `create_invite(db, inviter) -> str`,
     `join_token(db, raw) -> Token | None` (a poster, or an unused, unexpired invite), `join_url(settings, raw)`.
   - `register(db, token_id, name, password, color, face) -> Player`: one `write(db)`; the token must still be
     there (an invite also unused, and is marked used); name rules as `players.update_profile`, including
     "Former player"; `passwords.check_new`; `invited_by_id` from an invite. Raises `AuthError`.
4. `app/web/auth.py`:
   - `/auth/login` (`autocomplete` `username`, `current-password`): name, password, `next`. POST: `blocked` on
     `name_limiter` (by `name_key`) or `ip_limiter` → 429; a failed `authenticate` `hit`s both and answers 422
     "That name and password don't match."; else sign in.
   - `GET /join?t=` (route name `join`, outside the `/auth` prefix): signed in → `/`; valid → `session["join"] =
     {"tid": …, "at": …}`, 303 to `/auth/welcome`; otherwise 400 `auth/join_invalid.html`.
   - `/auth/welcome` needs a `join` entry younger than `JOIN_PENDING_S`; adds `password` and `password2` (must
     match) with `autocomplete="new-password"`, and the iPhone note (Decision 26); `register`, sign in, `/`.
5. `deps.is_admin(player)` reads `is_admin` (and not deleted), for `require_admin`, `app/web/matches.py` 304 and
   `services.matches._require_admin(player)`; `get_current_user` sets `session["pid"]` again (Finding 6). Config
   loses the email, SMTP and admin settings; `session_days = 365`; `main.py` has `name_limiter`, `ip_limiter`.
6. `anonymise` also clears `password_hash` and `is_admin`, and deletes the player's reset tokens and the unused
   invites they made. `merge_players` also moves `Token.created_by_id` and `Player.invited_by_id` to `keep`
   (`keep.invited_by_id` becomes `None` if it would be `keep`) and sets `keep.is_admin |= remove.is_admin`.
7. Remove the admin sign-in link and `login-link` (A4 adds reset links and the new commands). Settings: "Signed
   in as <name>", the delete text without email; privacy page per spec § Pages; design README without
   `sent.html` and the link form. Seed: no email.
8. Tests: `login(client, name, *, admin=False, password="correct horse", ...)` registers through
   `poster_token` → `/join` → `/auth/welcome` when no live player has the name, else POSTs `/auth/login`;
   `admin=True` sets `is_admin` in the database; `make_player(..., password=None, admin=False)`. Rewrite both
   `test_auth.py`, keeping the Origin, `next`, `require_user`, htmx, faces, root-path and logout tests.

### A4. Posters, invites, reset links and password change (sonnet + review) — **done**

- **Touches:** `app/services/auth.py` (new reset and change-password functions), `app/services/admin.py`,
  `app/web/admin.py`, `app/web/auth.py`, `app/web/players.py` (`settings_form` 56–59 and new routes),
  `app/templates/admin/index.html`, new `app/templates/admin/poster.html`, new
  `app/templates/players/invite.html`, new `app/templates/auth/reset.html`, `app/templates/players/settings.html`,
  `app/static/css/app.css`, `app/cli.py`, `docs/design/README.md` (§ Admin l. 110, § Profile and settings
  l. 135); tests `tests/web/test_admin.py`, `tests/web/test_players.py`, `tests/web/test_auth.py`,
  `tests/services/test_auth.py`, `tests/test_cli.py`.
- **Read:** `docs/spec.md` § Players and sign-in (l. 6–86), the Settings and Admin rows of § Pages (l. 215),
  § Command line (l. 288); `docs/design/README.md` § Rules (l. 7) and § Patterns (l. 65); Decisions 26–30.
- **Check:** `uv run pytest -q tests/web/test_admin.py tests/web/test_players.py tests/web/test_auth.py
  tests/services/test_auth.py tests/test_cli.py`, then the full check. Look at `/admin`, `/admin/poster` (and
  its print preview), `/me` and the invite page at 390 px and 1440 px (How to execute 4).
- **Done:**
  - `/admin/poster` shows one large QR code of the poster's join link and prints on one A4 page without header,
    nav or tab bar; Renew (behind a confirm) makes the old link answer 400 at `/join`.
  - "Invite a colleague" on `/me` shows a QR code and the link; a player who registers through it has
    `invited_by_id` set to the inviter.
  - A reset link from `/admin` or `reset-link Ada` sets a new password once and signs in.
  - On an empty database, `poster-link` lets the first player register and `make-admin <name>` opens `/admin`.
  - `/me` changes the password only with the right current one.
  - The report asks the user to scan the poster and an invite with a phone (Not verified).
- **Risks:**
  - `GET /auth/reset` uses nothing; a link 7 days and 1 minute old is refused (`test_reset_get_does_not_consume`,
    `test_reset_expired`).
  - A second reset link for the same player kills the first (`test_reset_replaces_older`); a deleted player's
    link is refused (`test_reset_deleted_player`).
  - `GET /me/invite` makes nothing (405, `test_invite_needs_post`).
  - A wrong current password: 422, and the old password still works (`test_change_password_wrong_current`).
  - The new admin routes answer 404 to non-admins (`test_admin_routes_hidden` picks them up from `app.routes`).
  - `make-admin` and `reset-link` with an unknown or deleted name exit 1 and change nothing
    (`test_cli_unknown_name`); `poster-link --renew` stops the old link (`test_cli_poster_renew`).
- **Stop if:** the QR code on screen doesn't scan at the size chosen, or printing seems to need a PDF library.

1. `app/services/auth.py`: `RESET_TTL = timedelta(days=7)`; `create_reset(db, player, created_by=None,
   ttl=RESET_TTL) -> str` (deletes the player's unused reset tokens first); `reset_token(db, raw) -> Token |
   None` (unused, unexpired, live player); `reset_password(db, raw, password) -> Player` (one `write`: check
   again, set the hash, mark used, stamp `last_login_at`; `AuthError` otherwise); `change_password(db, player,
   current, new)`; `reset_url(settings, raw)` (`BASE_URL` + `/auth/reset?t=`).
2. `/auth/reset`: GET shows the form (new password twice) or a 400 page; POST resets, signs in, redirects to `/`.
3. `/me`: an "Invite a colleague" form, `POST /me/invite`, renders `players/invite.html`: `qr_svg(join_url,
   "Join ITP Open")` about 280 px wide, the link with a copy button (`data-copy`), "Works once, until HH:MM"
   (local), and a "New code" button. A "Change password" section: current, new, repeat; `POST /me/password`
   redirects to `/me?saved=password`.
4. `/admin`: a "Table poster" section with "Print poster" (`GET /admin/poster`) and "Renew" (`POST
   /admin/poster/renew` in a `dialog.confirm`, then a flash: the old poster stopped working). A "Reset link"
   section where the sign-in link was: a select of live players; `POST /admin/resets` shows the link once (copy
   button, its QR code, valid until …). `admin.create_reset_link(db, settings, admin, player) -> ResetLink`.
5. `admin/poster.html`: "Join the ITP Open ladder", the QR code about 14 cm wide, three short steps (scan; pick a
   name, ball and password; record your matches) and the link in small mono type. `@media print` in `app.css`
   hides `.site-header`, `.site-footer`, `.tabbar` and buttons.
6. CLI (spec § Command line): `poster-link [--renew]` prints `join_url` of `poster_token` (or `renew_poster`);
   `make-admin NAME` sets `is_admin`; `reset-link NAME [--days 7]` prints `reset_url`.

### A5. Badges, admin rights on /admin, stored admin decisions (sonnet + review) — **done**

- **Touches:** `app/services/matches.py` (`decided_by_admin` 56–66, `admin_set_status` 215, `admin_correct` 230,
  new `mark_seen`), `app/services/queries.py` (new `Badges`, `badges`), `app/web/deps.py` (`get_current_user`),
  `app/web/templating.py` (`_user_context` 82–87), `app/web/matches.py` (`detail`), `app/services/admin.py`
  (new `set_admin`), `app/web/admin.py`, `app/templates/admin/index.html`, `app/templates/base.html` (Admin
  link 44, `.header-actions` 46–57), `app/templates/players/settings.html`, `app/static/css/app.css`,
  `docs/design/README.md` (§ Patterns l. 65); new `tests/web/test_badges.py`, `tests/services/test_matches.py`,
  `tests/web/test_admin.py`.
- **Read:** `docs/spec.md` § Matches (l. 88, badges l. 102), the Admins and Merge bullets of § Players and sign-in
  (l. 64, 75); `docs/design/README.md` § Patterns (l. 65); Decisions 30–32.
- **Check:** `uv run pytest -q tests/web/test_badges.py tests/services/test_matches.py tests/web/test_admin.py`,
  then the full check. Look at the header with both badges at 390 px and 1440 px: `document.documentElement
  .scrollWidth <= innerWidth` (DevTools MCP if available; otherwise screenshots, and say so).
- **Done:**
  - After Ada records a match against Bob, Bob's pages show a badge "1" that links to the match; opening it clears
    the badge; 48 hours later, or after a withdrawal or an admin's decision, it is gone too.
  - Admins see the count of disputed matches on the Admin link (top nav, `/me`) and, on phones, in the header;
    other players never.
  - `/admin` lists the admins with Revoke (not for yourself) and makes another live player an admin.
  - `decided_by_admin` reads `admin_decided`; an admin merged into a party of a match they decided leaves the
    decision final (`test_merge_keeps_admin_decision`).
- **Risks:**
  - The match page that clears the badge no longer shows it itself (`test_badge_cleared_on_open`).
  - The reporter's or a stranger's visit marks nothing (`test_only_opponent_marks_seen`).
  - Revoking your own rights and granting to a deleted player are refused with 422 (`test_cannot_revoke_self`,
    `test_grant_deleted_refused`).
  - A dispute and a withdrawal leave `admin_decided` false (`test_player_actions_not_admin_decided`).
- **Stop if:** the header can't fit a badge at 390 px without dropping the avatar link.

1. `decided_by_admin(match)` returns `match.admin_decided`; `admin_set_status` and `admin_correct` set it.
2. `matches.mark_seen(db, match, player) -> bool`: sets `opponent_seen_at` once, only for the opponent.
3. `queries.badges(db, player, admin, now) -> Badges(new_matches: list[int], disputes: int)`: `new_matches` are
   the ids, oldest first, of matches with `opponent_id == player.id`, `status == "active"`, not
   `admin_decided`, `created_at >= now - DISPUTE_WINDOW` and no `opponent_seen_at`; `disputes` counts disputed
   matches for admins, else 0.
4. `get_current_user` stores `request.state.badges` (`None` signed out); `_user_context` passes `badges`. The
   match `detail` route calls `mark_seen` before rendering and, if it changed, computes the badges again.
5. Header, before the avatar: with new matches, `a.badge-link` to the oldest (`aria-label` "N new match(es)
   against you"), a small ball-orange count with an ink outline; for admins with disputes, a `.phone-only` one to
   `/admin`. The Admin links (top nav, `/me`) get `<span class="count">N</span>` and a visually hidden "open
   disputes".
6. `admin.set_admin(db, actor, player, grant: bool)` refuses revoking yourself and deleted players
   (`AdminError`). `/admin` gets an "Admins" section; `POST /admin/admins` takes `player_id` and `grant` (1/0).
7. Design README § Patterns: the badge.

## W. Pages

### W1. Home and leaderboard (sonnet) — **done**

- **Touches:** new `app/services/queries.py`, `app/web/pages.py`, new `app/templates/home.html`,
  new `app/templates/leaderboard.html`, new `app/templates/partials/leaderboard_table.html`,
  new `tests/services/test_queries.py`, new `tests/web/test_home.py`, new `tests/web/test_leaderboard.py`.
- **Read:**
  - `docs/spec.md` § Semesters (l. 73) and § Pages (l. 115).
  - Mockups: `docs/design/mockups/MobileHome.dc.html` (l. 38–120), `docs/design/mockups/Main.dc.html`
    (l. 41–170), `docs/design/mockups/MobileLeaderboard.dc.html` (l. 40–77) and
    `docs/design/mockups/Leaderboard.dc.html` (l. 45–108).
- **Check:** `uv run pytest -q tests/services/test_queries.py tests/web/test_home.py tests/web/test_leaderboard.py`,
  then the full check.
- **Done:**
  - On the seeded database, `/` and `/leaderboard` render as the mockups at both widths.
  - `/leaderboard?view=semester` ranks by semester gain.
  - An htmx request (with `HX-Request`) returns only the table partial.
  - Home shows the rank card only when signed in.
- **Risks:**
  - A provisional player appears under "Visiting researchers", not ranked (`test_provisional_split`).
  - An empty database renders both pages with "No matches yet" (`test_empty_state`).
  - A semester with no matches yet (`test_semester_view_empty`).
  - The 7-day change for a player without matches in the window is 0 (`test_seven_day_change`).

1. `queries.py`, read-only, returning dataclasses:
   - `leaderboard(db, settings, view) -> Board(ranked, visiting)`.
   - `podium(db, n=6)`, `latest_matches(db, n=4)`, `recent_awards(db, n=3)`.
   - `semester_counters(db, settings)`: matches, active players, points played (detailed only), and awards
     unlocked.
   - `rank_card(db, settings, player)`: rank, tier, progress, and 7-day change.
   - `form_points(db, player_ids, n=10) -> dict[id, list[float]]` in one query.
2. Home follows `MobileHome` on phones and `Main` on desktop:
   - The hero is the two SVG layers with the parrots between them, plus the pause button; the desktop hero has
     the dimension lines.
   - Then the rank card, counters, podium (desktop) or top 3 (phone), latest matches with an "upset" tag, and
     recently unlocked awards.
3. Leaderboard:
   - A segmented All time / This semester control (links that work without JS; htmx swaps the partial and pushes
     the URL).
   - The table partial is wrapped in `hx-get` with `hx-trigger="every 30s"`.
   - Rows slide in one after another. Provisional players are listed in a "Visiting researchers" list, and the
     tier ladder sits beside (desktop) or below (phone).
   - The avatar of each row has `view-transition-name: player-{id}`.

### W2. Record a match, match detail and list, notifications (sonnet + review) — **done**

- **Touches:** new `app/web/matches.py`, new `app/templates/matches/new.html`,
  new `app/templates/matches/partials/preview.html`, new `app/templates/matches/partials/opponents.html`,
  new `app/templates/matches/detail.html`, new `app/templates/matches/list.html`,
  new `app/templates/emails/match_recorded.txt`, new `app/templates/emails/dispute.txt`, `app/static/js/app.js`,
  `app/static/css/app.css`, `app/main.py`, new `tests/web/test_matches.py`.
- **Read:** `docs/spec.md` § Matches (l. 28) and the Record match and Match rows of § Pages (l. 115).
  `docs/design/mockups/MobileRecord.dc.html` (all).
- **Check:** `uv run pytest -q tests/web/test_matches.py`, then the full check.
- **Done:**
  - Signed in, a 3–1 can be recorded with JS and also as a plain form POST without htmx.
  - The detail page shows the rating changes, and the ball burst plays once (only with `?new=1`).
  - The opponent gets the email with a dispute link.
  - Dispute and withdraw work within the window and are hidden after it.
  - A dispute emails the admins.
- **Risks:**
  - The preview with half-filled games shows a hint, not a 500 (`test_preview_incomplete`).
  - A game after the decision is rejected with the domain message (`test_reject_extra_game`).
  - A signed-out POST to `/matches` redirects to sign-in (`test_record_requires_login`).
  - A deleted opponent can't be chosen (`test_deleted_opponent_hidden`).

1. `GET /matches/new`:
   - Opponent chips (recent opponents first) and `hx-get matches/opponents?q=` search with `delay:250ms`.
   - Format as `.seg` radios.
   - Game rows of two number inputs, with − and + stepper buttons from `app.js`; rows beyond the format are
     hidden.
   - A "quick entry: games only" toggle.
   - `datetime-local` defaulting to now, with `min` 7 days back.
2. `POST /matches/preview` (htmx, triggered on `change` and on `input delay:300ms`) renders `preview.html`: the
   two callout cards as in the mockup (before ●─▶ after, Δ, "Promoted to …") and the line "Match decided: you
   win 3–1", or the validation message.
3. `POST /matches` calls `record_match`, sends the opponent's email in the background, and redirects with 303 to
   `/matches/{id}?new=1`. On error the form is shown again with values and message (422).
4. The detail page shows scores, games, callouts with count-up, and the withdraw or dispute forms behind
   `<dialog>` confirms. The ball burst is a canvas in `app.js` with about 24 orange and white balls under
   gravity, about 1.2 s, skipped under reduced motion.
5. `GET /matches` lists matches newest first, 30 per page with `?page=`.

### W3. Profile and settings (sonnet) — **done**

- **Touches:** `app/services/queries.py`, new `app/services/players.py`, new `app/web/players.py`,
  new `app/templates/players/profile.html`, new `app/templates/players/settings.html`,
  new `app/templates/macros/charts.html`, `app/main.py`, new `tests/web/test_players.py`,
  `tests/services/test_queries.py`.
- **Read:** `docs/spec.md` § Players and sign-in (l. 6) and the Profile and Settings rows of § Pages (l. 115).
  `docs/design/README.md` § Patterns (l. 47).
- **Check:** `uv run pytest -q tests/web/test_players.py tests/services/test_queries.py`, then the full check.
- **Done:**
  - `/players/{id}` shows everything in the spec's Profile row.
  - `/me` changes name, colour and face, and deleting the account anonymises it and signs out.
  - The deleted player's old profile URL shows "Former player" with matches but no email anywhere.
- **Risks:**
  - Nemesis needs at least 3 matches together (`test_nemesis_min_matches`).
  - Renaming to an existing name in another case is refused (`test_rename_conflict`).
  - The rating chart with one point, or none, renders without dividing by zero (`test_chart_degenerate`).
  - `name_key` is unique, so a deleted account gets the placeholder `former-{id}` while the shown name is
    "Former player", so deleting two accounts works (`test_delete_two_accounts`).

1. Queries:
   - `profile(db, settings, player)`: tier, rank, W–L, current and best streak, and rating history from
     `RatingChange`.
   - `head_to_head(db, player)`: opponent, played, wins, losses, last played.
   - Nemesis and favourite opponent; earned awards with dates; recent matches.
2. `charts.html`:
   - `rating_chart(points, w, h)`: an inline SVG polyline over match number, with faint tier bands and their
     labels, and a halftone area under the line.
   - The line draws itself with `stroke-dasharray` under `no-preference`.
3. The profile has the avatar (`view-transition-name: player-{id}`), name, tier and rating, the chart,
   stat cards, the head-to-head table, an award shelf (locked coins greyed), and recent matches.
4. `services/players.py`: `update_profile(db, player, name, color, face)`, and `delete_account(db, settings,
   player)`, which sets `deleted_at`, clears the email, sets the name to "Former player" and `name_key` to
   `former-{id}`. Then clear the session.

### W4. Stats, awards, semester archive, about (sonnet) — **done**

- **Touches:** `app/services/queries.py`, new `app/web/stats.py`, new `app/templates/stats.html`,
  new `app/templates/awards.html`, new `app/templates/semesters/index.html`,
  new `app/templates/semesters/detail.html`, new `app/templates/about.html`, `app/templates/macros/charts.html`,
  `app/main.py`, new `tests/web/test_stats.py`, new `tests/services/test_archive.py`.
- **Read:** `docs/spec.md` § Semesters (l. 73), § Awards (l. 88), and the Stats, Awards, Archive and About rows of
  § Pages (l. 115).
- **Check:** `uv run pytest -q tests/web/test_stats.py tests/services/test_archive.py`, then the full check.
- **Done:**
  - All four pages render on the seeded database and on an empty one.
  - The archive for a past semester ranks by the rating after each player's last match before the semester's end.
- **Risks:**
  - A player whose first match is after the semester is not in that semester's table (`test_archive_excludes_later`).
  - The heatmap uses local hours: a match at 19:30 UTC in winter falls in the 20:00 cell (`test_heatmap_local`).
  - Upsets use ratings before the match, not current ratings (`test_upsets_use_before`).

1. Queries:
   - `weekly_counts(db, settings, weeks=16)`.
   - `heatmap(db, settings) -> 7×24 counts`.
   - `biggest_upsets(db, n=5)` and `longest_games(db, n=5)` (detailed only, by total points).
   - `rivalries(db, n=5)`.
   - `award_holders(db)` and `archive(db, settings, semester)`.
2. Charts:
   - `bar_chart(counts)` uses ink outlines with table-blue fill and halftone on the latest bar.
   - `heatmap(grid)` uses halftone dots whose radius scales with the count.
3. The About page explains Elo for physicists, with the formulas from the spec, the K and margin values, the tier
   ladder with avatars, and every award.

### W5. Admin (sonnet + review) — **done**

- **Touches:** new `app/services/admin.py`, new `app/web/admin.py`, new `app/templates/admin/index.html`,
  new `app/templates/admin/match_edit.html`, new `app/templates/admin/merge.html`, `app/main.py`,
  new `tests/web/test_admin.py`.
- **Read:** `docs/spec.md` § Matches (l. 28), § Players and sign-in (l. 6), and the Admin row of § Pages (l. 115).
- **Check:** `uv run pytest -q tests/web/test_admin.py`, then the full check.
- **Done:**
  - An admin can reinstate or void disputed matches, void or correct any match, create a 7-day sign-in link
    (shown once with a copy button), and merge two players.
  - Every action rebuilds the ratings.
- **Risks:**
  - A non-admin gets 404 on every admin GET and POST (`test_admin_routes_hidden`; parametrise over all routes
    from `app.routes`).
  - A merge of players who played each other is refused (Decision 22; `test_merge_refused`).
  - A correction with invalid scores is refused and nothing changes (`test_correct_invalid`).
  - A link for a domain that isn't allowed works, with a visible warning (`test_admin_link_any_domain`).

1. `services/admin.py`: `merge_players(db, settings, keep, remove)` moves matches, sets `remove` to deleted
   (anonymised), and rebuilds. Status and corrections call D5's `admin_*` functions.
   - Before `remove` is anonymised (or ever deleted), reassign every foreign key that points at it to `keep`:
     `matches.reporter_id`, `matches.opponent_id`, `matches.status_changed_by_id`, `login_tokens.created_by_id`,
     `rating_changes.player_id` and `player_awards.player_id` (the last two are rewritten by the rebuild anyway),
     plus any column added later; check `grep ForeignKey app/models.py`. `status_changed_by_id` matters for
     `matches.decided_by_admin`: a dispute left pointing at `remove` would read as an admin decision
     (`test_merge_moves_every_reference`).
2. The pages are plain: a disputed-matches list at the top with the reasons, all matches paginated with
   Void/Edit, a link generator form, and a merge form with two selects behind a `<dialog>` confirm.

### W6. Error pages, privacy page, icons and manifest, accessibility pass (sonnet) — **done**

- **Touches:** `app/main.py`, new `app/templates/errors/404.html`, new `app/templates/errors/500.html`,
  new `app/templates/errors/403.html`, new `app/templates/privacy.html`, `app/templates/base.html`,
  `app/web/pages.py`, new `app/static/manifest.webmanifest`, new `app/static/img/icon.svg`,
  new `app/static/img/icon-192.png`, new `app/static/img/icon-512.png`, new `scripts/make_icons.py`,
  `app/web/templating.py`, `docs/design/README.md`, `tests/web/test_base.py`, new `tests/web/test_errors.py`,
  `app/templates/admin/merge.html`, `app/static/js/app.js`, `tests/web/test_admin.py`.
- **Read:** the Privacy row of `docs/spec.md` § Pages (l. 115); `docs/design/README.md` § Rules (l. 7).
- **Check:** `uv run pytest -q tests/web/test_errors.py`, then the full check.
- **Done:**
  - Unknown paths give a styled 404, "Ball out of bounds", with a ball rolling off the table edge (static under
    reduced motion).
  - The 403 and 500 pages render.
  - `/privacy` lists the stored data (email, name, avatar, matches, sign-in times) and `PRIVACY_CONTACT`.
  - The manifest is valid and linked, so the app can be added to a phone's home screen.
  - Home, Leaderboard and Record match have no missing labels or contrast failures (Lighthouse accessibility
    ≥ 95, if the DevTools MCP is available).
  - `nav_url` is gone: `base.html` builds its nav, tab bar, footer and profile links with `url_for`, so a missing or
    misspelled route name fails the tests (`test_styleguide_renders_base` renders every link, signed in and out).
  - Admins see an "Admin" link to `/admin` in the nav; nobody else does (`test_admin_link_in_nav`).
  - The merge confirm on `/admin` can't fail silently with an empty player select.
- **Risks:**
  - A 404 under `ROOT_PATH` still loads its CSS (`test_404_root_path`).
  - A 500 page must not leak the traceback when `DEBUG` is off (`test_500_no_trace`).

1. Exception handlers render the templates for 403, 404 and 500, and keep JSON for `/healthz`.
2. `scripts/make_icons.py` (`uv run --with pillow python scripts/make_icons.py`) draws the orange ball buddy:
   an ink outline, a happy face and halftone dots, at 192 and 512 px with a maskable safe zone. The PNGs are
   committed.
3. Manifest: name "Spin Physics", `display: standalone`, `theme_color #f4efe6`, `background_color #f4efe6`,
   `start_url` and `scope` through `url_for`. Since the manifest is static, write it with relative URLs.
4. Accessibility pass: landmarks, the skip link target, visible `:focus-visible` rings in ball orange with ink,
   `aria-current` on nav and tabs, and form errors linked with `aria-describedby`.
5. With `/privacy` in place, every nav target exists (F2 review follow-up): switch `base.html`'s nav, tab bar,
   footer and profile links from `nav_url(...)` to `url_for(...)`, delete `nav_url` from `templating.py`, and
   drop its paragraph from `docs/design/README.md` § Components and templating. Render the base page once with
   a signed-in user too, so the profile link is resolved in a test.
6. Admin link (W5 review follow-up): `base.html` shows an "Admin" link, built with `url_for('admin')`, in the
   top nav and on the settings page (or the tab bar's profile area) only when `is_admin` is true.
   `test_admin_link_in_nav` checks that a signed-in admin sees it and that a signed-out visitor and a signed-in
   non-admin don't.
7. Merge confirm (W5 review follow-up, part of the accessibility pass): today the required `keep` and `remove`
   selects sit outside the modal `<dialog>`, so pressing Merge with an empty select can do nothing visible.
   Either check the form (`reportValidity()`) before `showModal()` and keep the dialog closed when it fails, or
   move the selects so the browser can show its message. Without JavaScript the `<noscript>` button still posts
   and the server answers "Pick both players".

## X. Delivery

### X1. Docker image, compose example, backup, CI and release workflows (sonnet + review) — **done**

- **Touches:** new `Dockerfile`, new `.dockerignore`, new `docker/entrypoint.sh`,
  new `docker-compose.example.yml`, new `.env.example`, new `.github/workflows/ci.yml`,
  new `.github/workflows/release.yml`, `app/cli.py`, `app/main.py`, `app/config.py`, `docs/spec.md`,
  `tests/web/test_base.py`, `tests/web/test_errors.py`, new `tests/test_backup.py`.
- **Read:** `docs/spec.md` § Configuration (l. 141); Decisions 18, 20 and 23.
- **Check:** `uv run pytest -q tests/test_backup.py`, then the full check; `docker build -t spin-physics:dev .`
  (start the Docker daemon first, or say that it couldn't run).
- **Done:**
  - `docker run --rm -p 8000:8000 -e DEBUG=1 spin-physics:dev` answers `/healthz` with 200 and runs migrations on
    start.
  - The image runs as a non-root user, with `/data` as a volume.
  - `python -m app.cli backup /data/backups/x.db` writes a consistent copy while the app runs.
  - Both workflows pass `actionlint` (`uvx --from actionlint-py actionlint`) if it's available.
- **Risks:**
  - The backup while a write is happening must still be a valid SQLite database (`test_backup_consistent` uses
    the `sqlite3` backup API and `PRAGMA integrity_check`).
  - A tag that isn't semver mustn't publish `latest`; the metadata-action only on `v*.*.*`.
  - `/data` must be writable by the non-root user; the entrypoint fails with a clear message otherwise.

1. The `Dockerfile` has two stages:
   - Build: `ghcr.io/astral-sh/uv:python3.14-bookworm-slim` running `uv sync --locked --no-dev` into `/app/.venv`.
   - Final: `python:3.14-slim-bookworm`, copying the venv, `app/`, `migrations/` and `alembic.ini`.
   - `USER 10001`, `ENV DATABASE_URL=sqlite:////data/spin.db`, `VOLUME /data`, `EXPOSE 8000`.
   - A `HEALTHCHECK` with Python `urllib` against `/healthz`.
   - The OCI label `org.opencontainers.image.source`.
2. `entrypoint.sh` runs `alembic upgrade head`, then `exec uvicorn app.main:create_app --factory --host 0.0.0.0
   --port 8000 --proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-*}" --root-path "${ROOT_PATH:-}"`.
   - `ROOT_PATH` goes to uvicorn, not to `FastAPI(root_path=...)` (F2 review follow-up): drop the argument from
     `create_app`, which removes the `FastAPIDeprecationWarning`, and drop `Settings.root_path` if nothing else
     reads it. `templating.url_for` already reads `scope["root_path"]`.
   - The ROOT_PATH tests (`test_root_path_links`, W6's `test_404_root_path`) set the prefix with
     `TestClient(app, root_path="/pp")` and stay green.
   - Update the `ROOT_PATH` row of `docs/spec.md` § Configuration: uvicorn receives it through `--root-path`.
3. `ci.yml` runs on pushes to any branch and on pull requests: `astral-sh/setup-uv`, then `uv sync --locked`,
   ruff and pytest.
4. `release.yml` runs on tags `v*.*.*`:
   - The same test job, and a build job that `needs` it.
   - Build with `docker/setup-qemu-action` and `docker/setup-buildx-action`, log in to `ghcr.io` with
     `GITHUB_TOKEN` (`permissions: packages: write`), and use `docker/metadata-action` with semver tags
     `{{version}}` and `{{major}}.{{minor}}` plus `latest`.
   - `docker/build-push-action` for `linux/amd64,linux/arm64`, with the GHA cache.
5. `docker-compose.example.yml` and `.env.example` cover every setting from the spec, with comments. The compose
   file has one service, a named volume at `/data`, and port `127.0.0.1:8000:8000` for the user's proxy.
6. CLI: `backup DEST` uses `sqlite3.connect(src).backup(dst)` and prints the size.

## R. Rebrand

### R1. Rebrand to ITP Open: name and header wordmark (sonnet + review) — **done**

- **Touches:**
  - Name: the 40 files `git grep -l "Spin Physics" -- app tests docs/spec.md docs/design/README.md Dockerfile
    .env.example` lists at `cfca4a4`: 24 `{% block title %}` lines, page text, the three emails,
    `app/web/auth.py` 88, `app/cli.py` 38, `app/config.py` 41, the manifest, `icon.svg`'s `<title>`, the comment
    heads of `app.css` and `app.js`, `Dockerfile` 13 (the OCI `title` label only), `.env.example`, the docs, and
    the asserts in `tests/web/test_base.py` 37 and `tests/web/test_errors.py` 146.
  - Wordmark: `app/templates/base.html` (`.logo` 34–38), `app/templates/macros/ui.html` (new `wordmark()`),
    `app/static/css/app.css` (`.logo`/`.wordmark` 129–137, `.wordmark` 649), new
    `app/static/img/wordmark-streak.svg`, new `app/static/img/wordmark-ball.svg`, `docs/design/README.md`
    (§ Type l. 43, new § Wordmark), new `tests/web/test_brand.py`, `tests/test_cli.py`.
  - Not touched: `app/static/img/itp-logo.svg` (the official logo, cropped, already committed),
    `docs/design/mockups/*.dc.html` (references; the one a test loads, `Avatar.dc.html`, lacks the
    name), the package name, `uv.lock`, the compose file, the workflows, `spin.db`, the plan's file name.
- **Read:** `docs/design/wordmark/header-wordmark.html` (the 24 px header wordmark to port) and
  `canvas.dc.html` beside it (the whole design canvas; its `/_blob/…` URLs don't resolve here);
  `docs/design/README.md` § Rules (l. 7) and § Patterns (l. 47–64, the sprite rule).
- **Check:** `uv run pytest -q tests/web/test_brand.py tests/web/test_base.py tests/web/test_errors.py
  tests/test_cli.py`, then the full check. Look at the header at 390 px and 1440 px (How to execute 4).
- **Done:**
  - `git grep -n "Spin Physics" -- app tests docs/spec.md docs/design/README.md Dockerfile .env.example` prints
    nothing; every page title ends in "· ITP Open" (home: "ITP Open").
  - The header shows the wordmark and no ball-buddy avatar; the link's accessible name is "ITP Open".
  - At 390 px and 1440 px, `document.documentElement.scrollWidth <= innerWidth` on Home and Record match, signed
    in and out (DevTools MCP if available; otherwise screenshots, and say so).
  - Lighthouse accessibility on Home stays ≥ 95 (if the DevTools MCP is available).
- **Risks:**
  - A leftover old name in a page or an email (`test_no_old_name_in_pages`, `test_no_old_name_in_emails`).
  - The wordmark has no accessible name, or a doubled one like "ITP Open pen"
    (`test_wordmark_accessible_name`).
  - Wordmark assets break under `ROOT_PATH` (`test_wordmark_root_path`).
  - New page ids or an unguarded animation (`test_sprite_ids_unique`, `test_css_motion_guard`); the wordmark is
    static, so reduced motion needs no variant. Overflow at 390 px is checked by hand (Done 3).
- **Stop if:** the logo would need altering to fit, or the header can't fit 390 px without dropping Sign in.

1. Name: "Spin Physics" becomes "ITP Open" everywhere in Touches, sentences otherwise kept (manifest `name` and
   `short_name`, `ITP Open <noreply@localhost>`, "Your ITP Open sign-in link"). The app icon stays the ball buddy.
2. Assets, from `docs/design/wordmark/header-wordmark.html` (logo coordinates: 1 em = 1/0.003465 pt; logo
   baseline y = 293.7; logo box 2.8 em wide, .872 em above the baseline; then a .12 em gap and a .7 em ball):
   - `wordmark-streak.svg`: the first `<svg viewBox="13 0 960 380">` of the fragment, with
     `xmlns="http://www.w3.org/2000/svg"` added, `aria-hidden` and `style` dropped. It holds the tapering
     streak (in-front segments carry a `#f4efe6` outline; behind segments are left out) and the maroon contact
     mark `<ellipse cx="217" cy="298" rx="40" ry="12">`. Its `hdg`/`hdk` ids stay inside the file.
   - `wordmark-ball.svg`: the fragment's ball (shadow `#b4c8c2` blurred 3.5, fill `#ff7a1a`, ink ring 6.5, no
     shading at header size), with the viewBox widened to `-15 -15 115 115` so the blurred shadow isn't clipped.
   - Fallback: in `docs/design/wordmark/`, `uv run --no-project --with pillow python -c "from styles import
     streak; from paths import drive; print(streak(drive, 'wm', 2, 26, 10, '#f4efe6')[1])"` prints the same
     streak (checked). `gen5.py` builds the canvas; its output path and `LOGO_URL` are the design session's.
3. Macro `wordmark()` in `macros/ui.html`, for `base.html` and the styleguide (replacing its `.wordmark` line):
   `<span class="wm" role="img" aria-label="ITP Open"><span class="wm-itp"><img src="…itp-logo.svg" alt="">
   <img class="wm-streak" src="…wordmark-streak.svg" alt=""></span><img class="wm-ball" src="…" alt="">
   <span class="wm-pen">pen</span></span>`, every `src` through `url_for('static', path=…)`, no inline
   style. In `base.html` the `.logo` link holds only `{{ wordmark() }}`; the `avatar(...)` call goes (keep the
   `player_avatar` import).
4. CSS in `app.css`, replacing `.wordmark` (sizes in em of `.wm`'s font size: 21 px, 24 px from 900 px):
   - `.wm`: `inline-flex`, `align-items: baseline`, `line-height: 1`, `#702729`, Fraunces, padding `.1em .1em
     .15em .1em`. `.wm-itp`: relative, `2.8em` × `.872em`, `margin-right: .12em`; its logo `img` absolute at
     0 0, `2.8em` × `1.116em`.
   - `.wm-streak`: `position: absolute; left: 0; top: -.1455em; width: 3.3264em; height: 1.3167em`.
   - `.wm-ball`: a .7em box, margin `0 .03em 0 .01em`; the widened viewBox makes the image 1.15em, offset
     `-.15em` (negative margins or a wrapper). It must sit as in the canvas.
   - `.wm-pen`: `display: inline-block; margin-left: -.16em; font-weight: 500; font-style: normal;
     font-variation-settings: 'SOFT' 0, 'WONK' 0, 'opsz' 144; transform: skewX(-33deg); transform-origin: 0 .86em;
     filter: drop-shadow(.2em .06em .03em #b4c8c2)`. The self-hosted Fraunces has all three axes.
5. `docs/design/README.md`: a § Wordmark (pieces, numbers, the weave: in front of the I, behind the T, in front of
   the P's stem, through the hole, behind the bowl; the logo file is official and never edited); § Type l. 43
   names "the `pen` of the wordmark" instead of "the italic wordmark".
6. `tests/web/test_brand.py` (write the old name as `"Spin " + "Physics"` so the grep in Done stays clean):
   - `test_no_old_name_in_pages`: GET `/`, `/leaderboard`, `/stats`, `/awards`, `/about`, `/privacy`, the match
     list, `/semesters`, `/auth/login`, a 404, a profile and a match page (`tests/factories.py`), signed out and
     in; no old name, and `<title>` ends in "ITP Open".
   - `test_no_old_name_in_emails`: sign in, record a match, dispute it (`mailer`); no subject or body has the old
     name, and the sign-in subject has "ITP Open".
   - `test_wordmark_accessible_name`: in the `.logo` link, one `role="img" aria-label="ITP Open"`, every `<img>`
     has `alt=""`, and no `avatar` svg.
   - `test_wordmark_root_path`: with `TestClient(app, root_path="/pp")` the three wordmark `src`s start with
     `/pp/static/img/`, and each asset answers 200 with `image/svg+xml`.
   - In `tests/test_cli.py`, `test_cli_help_names_itp_open` checks the `--help` text.

## Z. Close

### Z1. README, CLAUDE.md, final walkthrough (sonnet) — **done**

- **Touches:** new `README.md`, new `CLAUDE.md`, `docs/spec.md`, `docs/design/README.md`.
- **Read:** this plan's Goal and "Not verified".
- **Check:** the full check, plus the walkthrough from the Goal's "Confirmed by", run by hand against
  `DEBUG=1`.
- **Done:**
  - The README covers what the app is (ITP Open, Decision 24), local development (`uv sync`, seed, run; sign in
    as a seeded player with `reset-link`), configuration (linking the spec table; no mail server needed),
    deployment (pull the image, compose, the reverse proxy needs `BASE_URL`/`ROOT_PATH` and forwarded headers;
    the first player opens the link from `docker compose exec spin python -m app.cli poster-link`, registers,
    and is made admin with `… make-admin <name>`; then print the poster from `/admin`), forgotten passwords
    (`/admin` or `reset-link <name>`), nightly backup by cron, and releasing (`git tag v0.1.0 && git push
    --tags`).
  - `CLAUDE.md` holds the How-to-execute rules and the layer rules from the Brief, in under 40 lines.
  - Every "Not verified" item is resolved or listed in the README as a known gap.

## P. ITP Open everywhere, an independent app, polish

### P1. ITP Open everywhere, and an independent app (sonnet + review) — **done**

- **Touches:**
  - Rename: `pyproject.toml` (`name` 2, `description` 4), `uv.lock` (847, from `uv lock`), `app/config.py`
    (`database_url` 26, `privacy_contact` 32), `app/main.py` (`session_cookie` 99), `Dockerfile` (`LABEL` 12–14,
    `DATABASE_URL` 18), `.env.example` (15–16, 31–32), `docker-compose.example.yml` (4–17), `docker/entrypoint.sh`
    (15), `.github/workflows/release.yml` (`images` 47), `README.md` (3, 10–11, 52, 60–61, 69, 77, 82), `CLAUDE.md` (1).
  - Independent app: `app/templates/privacy.html` (7, 33–36), `app/templates/about.html` (11),
    `app/static/manifest.webmanifest` (4), `app/templates/base.html` (footer 76–84), `app/static/css/app.css`
    (`.site-footer` 188–198), `docs/design/README.md` (a sentence on the footer line).
  - Tests: `tests/test_config.py`, `tests/web/test_errors.py` (`test_privacy_page` 121, `…_contact_from_settings`
    130), `tests/web/test_auth.py` (`test_session_renewed_on_visit` 317), `tests/test_backup.py` (36),
    `tests/web/test_matches.py` (`test_links_use_root_path` 399–420).
  - Not touched: the plan's file name, the `app` package, `docs/design/mockups/`, `docs/design/wordmark/`,
    `app/static/img/itp-logo.svg`, the OCI `source` label (the repository keeps its name), and the user's dev
    database `data/spin.db`, which the preview on port 8137 has open.
- **Read:** `docs/spec.md` intro (l. 3–7), the Privacy row of § Pages (l. 229), § Configuration (l. 277),
  § Container image (l. 316); Decisions 24, 35 and 36.
- **Check:** `uv lock && uv sync --locked && uv run pytest -q tests/test_config.py tests/web/test_errors.py
  tests/web/test_auth.py tests/web/test_brand.py tests/test_backup.py tests/web/test_matches.py`, then the full
  check. Look at `/privacy` and the footer at 390 px and 1440 px (How to execute 4).
- **Done:**
  - No product-name "spin" is left: this prints nothing. The allow-list is the CSS `-webkit-*-spin-button`, the
    design rule "No spin arrows", the plan's path and `test_brand.py`'s `OLD_NAME`; the mockups aren't edited.
    ```
    git grep -n -i spin -- . ':!docs/plans/' ':!docs/design/mockups/' \
      | grep -v -E 'spin-button|No spin arrows|spin-physics-v1\.md|"Spin " \+ "Physics"'
    ```
  - Nothing says the institute runs the app or holds its data: this prints nothing.
    ```
    git grep -n -i -E "institute's own server|ladder of the institute|of the Institute for Theoretical|institute's table-tennis organisers" -- . ':!docs/plans/'
    ```
  - `uv sync --locked` passes and `uv.lock` names the project `itp-open`; the full check is green.
  - The report tells the user to stop the preview and `mv data/spin.db data/itp-open.db` (with any `-wal` and
    `-shm` files) or reseed, and that the renamed cookie signs everyone out once.
- **Risks:**
  - The config default and the image disagree on the file name (`test_default_database_file` reads the
    `Dockerfile`'s `ENV` line too).
  - The privacy page still reads as the institute's, or the default contact makes a broken sentence
    (`test_privacy_names_the_operator`, with the default and with a custom `PRIVACY_CONTACT`).
  - The cookie keeps its old name somewhere (`test_session_renewed_on_visit` asserts `itp_open_session=`).
  - The rewording drops something spec § Pages requires (`test_privacy_page` keeps its needles).
- **Stop if:** a rename would need a migration or a change to the `app` package; the wording would need dropping
  the ITP name or logo; anything needs the preview on port 8137 stopped or `data/spin.db` touched.

Nobody runs the app yet, so nothing migrates (Decision 35). The rule for the wording (Decision 36): the institute
appears only as where the players and the table are, and in the name and logo; nothing says it runs, hosts,
provides or answers for the app or its data. "The institute's new table tennis table" on Home stays.

1. `pyproject.toml`: `name = "itp-open"`, description "Community-run Elo ladder, match tracker and awards for
   table-tennis players at ITP Heidelberg"; `uv lock` changes only the project's entry.
2. Database file `itp-open.db`: `app/config.py` `sqlite:///./data/itp-open.db`, the `Dockerfile`'s
   `sqlite:////data/itp-open.db`, `.env.example` 15–16, README's restore line. Session cookie `itp_open_session`.
3. Compose: service `itp-open`, volume `itp-open-data`, image `ghcr.io/hummerichsander/itp-open:latest`, backup
   example `/data/backups/itp-open-$(date +%F).db`. `release.yml`: `images: ghcr.io/${{ github.repository_owner
   }}/itp-open`. Entrypoint comment and README commands say `docker compose exec itp-open …` (cron line too).
   OCI `description` like the project's; `title` stays "ITP Open".
4. README: the image path; lines 10–11 become one line saying the GitHub repository is still `table-tennis`
   (renaming it is the owner's job, and GitHub redirects the old URL). `CLAUDE.md` heading `# ITP Open`.
5. Stray test names: `postgresql://localhost/itp_open`, `"Dr. Elo, room 4.12"`, root path `/pingpong` in
   `test_links_use_root_path` (base URL `http://testserver/pingpong`; asserts otherwise unchanged).
6. Wording, matching spec l. 3–7 and the Privacy row:
   - README line 3 like the spec's first sentence. About lede: "ITP Open is an independent ladder, run by players
     at the institute and not by the institute itself. Nobody edits a rating: …".
   - Privacy lede: what's stored; it is run independently by players, not by the institute, which processes none
     of this data; no tracking, no advertising, nothing passed on. "Who is responsible": this site is run by
     `{{ settings.privacy_contact }}`, who is responsible for the data on it; questions, corrections or requests
     go there. The sentence must read well with the default `the players who run this site`.
   - Manifest description "An independent table-tennis ladder for players at the ITP."
   - `.env.example` 31–32: a comment that this names whoever runs this copy and answers for its data (a name and
     how to reach them), with a placeholder value such as `Your name, room and how to reach you`.
   - Footer (Decision 36): one muted `p.footer-note` under the footer nav, "Run by players, not by the
     institute."; style under `.site-footer` in `app.css`; one sentence in `docs/design/README.md`.
7. Tests: `test_default_database_file` (`tests/test_config.py`: `Settings(_env_file=None, debug=True)` and the
   `Dockerfile` line); `test_privacy_names_the_operator` (`tests/web/test_errors.py`: the contact under "Who is
   responsible", "not by the institute" on `/privacy` and in the footer, `/about`'s lede, the manifest's
   description); `test_privacy_page` drops the "table-tennis organisers" needle.

### P2. Polish: styled cross-site 403, admin forms redirect, onboarding errors on their field (sonnet + review) — **done**

- **Touches:**
  - 403: `app/web/deps.py` (`OriginCheckMiddleware` 92–110), `app/main.py` (`_error_page` 28–42, middleware
    order 96–105).
  - Admin: `app/web/admin.py` (`index` 81–89, `admins` 119–131, `merge` 204–215),
    `app/templates/admin/index.html` (144), `app/templates/admin/merge.html` (5).
  - Onboarding: `app/services/auth.py` (`AuthError` 31, `clean_name` 263, `register` 271–309), `app/web/auth.py`
    (`_welcome_page` 108–116, `welcome_submit` 128–151), `app/templates/auth/welcome.html`.
  - Match page: `app/web/matches.py` (`detail` 264–272, `_load` 302–306).
  - Docs: `docs/design/README.md` (form errors, l. 236); `docs/spec.md` already says it (check l. 42–48, 69–95,
    233).
  - Tests: `tests/web/test_auth.py`, `tests/web/test_errors.py`, `tests/web/test_admin.py`
    (`test_grant_and_revoke_admin` 460, `test_merge_moves_matches_and_rebuilds` 231), `tests/web/test_badges.py`.
- **Read:** `docs/spec.md` § Players and sign-in, the Forgotten password, Admins, Merge and Origin bullets
  (l. 42, 69–95), and the Errors paragraph of § Pages (l. 233); Decisions 10, 40, 41 and 42.
- **Check:** `uv run pytest -q tests/web/test_auth.py tests/web/test_errors.py tests/web/test_admin.py
  tests/web/test_badges.py tests/web/test_matches.py`, then the full check. Look at the onboarding form with an
  error and at the 403 page at 390 px (How to execute 4).
- **Done:**
  - A cross-site POST from a browser gets 403 with "Foul serve" in the site's layout; with `HX-Request: true`, or
    when the page can't render, it gets today's plain text.
  - Granting, revoking and merging on `/admin` answer 303 to `/admin?granted=…`, `?revoked=…` or `?merged=…`,
    and the page shows the confirmation; the reset link is still shown in the POST's own answer.
  - On `/auth/welcome` only the field the error concerns has `aria-invalid="true"` and `welcome-error` in its
    `aria-describedby`.
  - An opponent's visit to a match page calls `queries.match_detail` once.
- **Risks:**
  - The refused request reaches the route (`test_origin_403_page` counts calls of a probe route: 0), and the
    existing `test_origin_check`, `test_origin_check_covers_auth_posts` and `test_session_renewed_on_visit` stay
    green after the middleware swap.
  - A render failure inside the middleware becomes a 500 (`test_origin_403_falls_back`: broken
    `app.state.templates`, and a bare Starlette app with the middleware and no `page`).
  - `?granted=x`, `?revoked=999` and `?merged=` of a deleted player show no confirmation and don't fail
    (`test_admin_flash_ignores_bad_ids`).
  - The badge still clears when the match page is opened (`test_badge_cleared_on_open`).
- **Stop if:** swapping the middleware order changes any existing test's result, or tying errors to fields needs
  more than the `field` attribute below.

1. 403 (Decision 40): `OriginCheckMiddleware(app, settings, page: Callable[[Request, int], Response | None] | None = None)`. On a
   refusal without `HX-Request: true` it sends `page(Request(scope, receive), 403)`; when there's no `page` or it
   returns None, today's `PlainTextResponse("Forbidden: cross-site request", 403)`. `create_app` adds it with
   `page=_error_page` and before `SessionMiddleware`, so it runs inside it (the last added is outermost) and
   `_error_page` shows the signed-in header. The request body is never read.
2. Admin (Decision 41): `admins` success redirects to `/admin?granted=<id>#admins-h` or `?revoked=<id>#admins-h`;
   `merge` success to `/admin?merged=<keep id>#merge-h`. `index` takes `granted`, `revoked`, `merged` (through
   `deps.form_id`, then the player; nothing for unknown or deleted ids) and passes `admins_done` ("Ada is now an admin." /
   "Ada is no longer an admin.") and `merged` (keep's name): `merge.html` says "Merged into Keep." (the removed
   account is "Former player" by then). 422 answers stay rendered. `POST /admin/resets` stays a rendered answer
   (spec l. 42–48); poster renew, match status and correct already redirect.
3. Onboarding (Decision 42): `AuthError(message, field: str | None = None)` keeps `.field`: `clean_name` and "That name is taken" use
   `"name"`, `register`'s password check `"password"`, the mismatch in `welcome_submit` `"password2"`, the
   avatar error none. `_welcome_page(..., error_field=None)`.
4. `welcome.html`: the hints get ids (`name-hint`, `password-hint`); each input's `aria-describedby` names its
   hint, plus `welcome-error` with `aria-invalid="true"` on the field in `error_field` only. The error
   `p.error#welcome-error[role=alert]` sits in that field's `.field`, or above the button when no field is named.
5. `_load` in `app/web/matches.py` uses `db.get(Match, match_id)` (404 if None), so `detail` builds the detail
   once, in `_detail_context`.
6. Design README l. 236: errors are linked with `aria-describedby` to the field they concern, which gets
   `aria-invalid`.
7. Tests: the Risks' tests; `test_welcome_error_on_its_field` (a one-letter name, a 7-character password, two
   different passwords); `test_grant_and_revoke_admin` and `test_merge_moves_matches_and_rebuilds` check the 303
   `Location`, then the followed page's text; `test_detail_builds_match_detail_once` (counting wrapper on
   `app.web.matches.queries.match_detail`).

## G. Global admin from the environment

### G1. Global admin from the environment (sonnet + review) — **done**

- **Touches:**
  - `app/config.py` (`Settings` 19–41), `app/main.py` (`create_app` 77–122; `FastAPI(...)` 80 gets a `lifespan`).
  - `app/services/auth.py` (new `env_admin_key`, `is_env_admin` after `is_admin` 99–101), `app/services/admin.py`
    (new `ensure_env_admin`; `create_reset_link` 31–40, `set_admin` 48–62, `merge_players` 65–112),
    `app/services/players.py` (`update_profile` 14–38, `delete_account` 41–54).
  - `app/web/players.py` (`_settings_page` 34–46, `settings_save` 68–90, `account_delete` 93–98, `password_change`
    101–125), `app/web/admin.py` (`_index` 47–59, `admins` 144–156), `app/cli.py` (`_reset_link` 167–182).
  - `app/templates/players/settings.html` (name 16–22, password 40–66, delete 84–102),
    `app/templates/admin/index.html` (reset select 122–125, admins 146–157), `app/templates/admin/merge.html` (17–20).
  - `.env.example` (after 31–33), `README.md` (34–35, 41–69); `docs/spec.md` already says it. Tests:
    `tests/conftest.py` (`settings` 14–22), `tests/test_config.py`, `tests/test_cli.py`, `tests/web/test_admin.py`
    (`set_admin` 529), new `tests/services/test_env_admin.py`, new `tests/web/test_env_admin.py`.
  - Not touched: `docker/entrypoint.sh` (migrates before uvicorn already), `docker-compose.example.yml` (reads
    `.env` via `env_file`, lists no variables), models and migrations.
- **Read:** `docs/spec.md` § Players and sign-in (l. 54–62, 75–96), § Pages rows Settings and Admin (l. 247, 254),
  § Configuration (l. 300–320), § Command line (l. 334–337), § Container image (l. 345–354); Decisions 28, 30, 43.
- **Check:** `uv run pytest -q tests/test_config.py tests/services/test_env_admin.py tests/web/test_env_admin.py
  tests/web/test_admin.py tests/web/test_players.py tests/test_cli.py`, then the full check. Once by hand, on a
  scratch database and port 8141 (never 8137 or `data/itp-open.db`): `seed --reset` with
  `DEBUG=1` and `DATABASE_URL` on a scratch file, then uvicorn `--factory` with `ADMIN_NAME`/`ADMIN_PASSWORD` too;
  sign in, look at `/me` and `/admin` at 390 px, stop it.
- **Done:**
  - With both set, a start leaves one live admin with that `name_key` and `ADMIN_PASSWORD`. Half the pair, a name
    of 1 or 25 characters or "former player", or a 7-character password: `Settings` raises `ValidationError`
    naming the variable, so `create_app()` and the CLI stop (`test_admin_name_rules` too).
  - For the env admin every refusal of step 4 answers 422 (CLI: exit 1) and changes nothing; merging another
    player into it as `keep` works. With neither set, the existing suite passes unchanged.
  - `.env.example` and README make the env admin the recommended first admin (poster link plus `make-admin` the
    alternative); `test_env_example_parses_but_needs_a_secret_key` still passes.
- **Risks:**
  - Half pair or short password accepted (`test_admin_pair_required`, `test_admin_password_rules`); new password
    doesn't win, or the same one rehashes (`test_restart_with_a_new_password`, `…_same_password_keeps_hash`).
  - A namesake differing in case and spacing isn't matched or gets a twin (`test_existing_player_becomes_env_admin`:
    "ada  LOVELACE" vs `ADMIN_NAME="Ada Lovelace"`, same id, now admin, password replaced).
  - The account can still be revoked, renamed, deleted, merged away or reset (`tests/web/test_env_admin.py`,
    `test_cli_reset_link_refuses_env_admin`); a shell-exported variable leaks into the suite.
- **Stop if:** it needs a model change or migration; the lifespan doesn't run under the `client` fixture's
  `TestClient`; any existing test changes its result with neither variable set.

1. `Settings`: `admin_name: str = ""`, `admin_password: str = Field("", repr=False)`. Validator `_check_env_admin`:
   empty is unset; one without the other → `ValueError("ADMIN_NAME and ADMIN_PASSWORD must be set together")`;
   `admin_name` stored cleaned (`" ".join(split())`), 2–24 characters, not "former player" in any case (the rule
   of `auth.clean_name`; `auth` imports `config`, so no import back); `passwords.check_new`, re-raised as
   `ValueError("ADMIN_PASSWORD: …")`. Never trim the password.
2. Nothing marks the account; `auth.env_admin_key(settings) -> str | None` and `auth.is_env_admin(settings,
   player) -> bool` (live, same key) find it.
   `admin.ensure_env_admin(db, settings) -> Player | None` in one `write(db)`: `find_by_name`; none → new
   `Player(display_name=settings.admin_name, name_key=…, avatar_color="orange", avatar_face="happy",
   is_admin=True, password_hash=…)`; else set `is_admin` if unset, and the hash only when `not verify(...) or
   needs_rehash(...)`; delete its unused `reset` tokens. Deleted namesakes have key `former-{id}`, never matched.
3. `main._lifespan(app)` (`asynccontextmanager`, `FastAPI(..., lifespan=_lifespan)`): when `admin_name` is set and
   `sqlalchemy.inspect(engine).has_table("players")`, `ensure_env_admin` on a session from
   `app.state.sessionmaker`; without the table, `logging.getLogger(__name__).warning(...)` saying to migrate or
   seed and restart. Import the service as `admin_service` (`admin` is the router).
4. Refusals (422 with the message; `settings` becomes the second parameter of `update_profile` and `set_admin`):
   - rename to another `name_key`: `AuthError("This name is set by the server (ADMIN_NAME). Change it there.",
     "name")`; `delete_account`: `AuthError("This account is set by the server (ADMIN_NAME) and can't be
     deleted.")`, rendered as `delete_error`, session kept.
   - `password_change`, before the limiter: `password_error="This password is set by the server (ADMIN_PASSWORD).
     Change it there and restart."`.
   - `AdminError`s: revoking it ("<name>'s admin rights are set by the server (ADMIN_NAME)"), a reset link
     ("<name>'s password is set by the server (ADMIN_PASSWORD)"), merging it as `remove` ("<name> is set by the
     server (ADMIN_NAME) and can't be merged away"). `cli._reset_link`: stderr "error: <name>'s password is set
     by ADMIN_PASSWORD; change it and restart the app", exit 1.
5. Templates: `_settings_page` passes `env_admin` and `delete_error`; for it the name input is `readonly` (hint
   "Set by the server (ADMIN_NAME)."), and the password and delete sections keep their headings and show a muted
   note (plus any error) instead of form, button and dialog. `_index` passes `env_admin_id`: `set by the server`
   (`muted-2`) instead of Revoke; left out of the reset and merge-`remove` selects.
6. `.env.example`: commented `# ADMIN_NAME=` and `# ADMIN_PASSWORD=` after `PRIVACY_CONTACT`: ensured on every
   start, both or neither, a namesake becomes the admin and loses its password, use a strong password (generate
   it like `SECRET_KEY`), edit and restart to change or recover it. README: Configuration names the pair;
   Deployment step 1 sets them, step 3 signs in with them (poster link plus `make-admin` the alternative);
   Forgotten passwords: the env admin edits `.env` and restarts; Local development: restart after `seed --reset`.
7. Tests: `conftest.settings` passes both as `""`. `tests/services/test_env_admin.py`: creation, namesake, deleted
   namesake, both restarts, reset links dropped, unset → None and no rows. `tests/web/test_env_admin.py`
   (`Settings` with `ADMIN_NAME="Root"`, `create_app`, `create_all`, `with TestClient`): sign-in after start; no
   tables → starts, warning in `caplog`; every refusal and the `/me` and `/admin` markup; merge into it as `keep`.

## U. Up for a game?

### U1. Board data: posts, responses, the contact column, expiry and cleanup (sonnet + review) — **done**

- **Touches:**
  - `app/models.py` (`__all__` 23; `Player` 26–53 gets `contact`; new `GamePost`, `GameResponse` at the end),
    new `migrations/versions/0003_board.py`.
  - New `app/domain/board.py`, new `app/services/board.py`; `app/services/players.py` (`anonymise` 72–84),
    `app/services/queries.py` (`Badges` 1060–1069, `badges` 1072–1093).
  - Tests: new `tests/domain/test_board.py`, new `tests/services/test_board.py`, `tests/test_migrations.py` (new
    `test_0003_*` after `test_0002_downgrade_restores_email_and_login_tokens` 162).
  - Not touched: `app/web/` and the templates (U2, U3); `app/services/admin.py` (`merge_players` 102–152 reaches
    the board only through `players.anonymise`); `migrations/versions/0001_initial.py` and `0002_accounts.py`.
- **Read:** `docs/spec.md` § Up for a game? (l. 167–206), the How to reach me, Deleting and Merge bullets of
  § Players and sign-in (l. 63–74, 114–120); Decisions 44–52.
- **Check:** `uv run pytest -q tests/domain/test_board.py tests/services/test_board.py tests/test_migrations.py
  tests/web/test_players.py tests/web/test_admin.py tests/web/test_badges.py`, then the full check.
- **Done:**
  - `alembic upgrade head` matches the models (`test_upgrade_head_matches_models`); `0003` downgrades to `0002`
    with every player kept and upgrades again.
  - The services do what spec § Up for a game? says for data: one post per player, windows in local time, expiry
    at the window end or local midnight, idempotent responses, unseen counts; deleting or merging a player leaves
    none of their posts, responses or contact line.
  - The report tells the user that their dev database needs `uv run alembic upgrade head` (the preview on port 8137
    fails on `players.contact` until then); the ticket itself never touches `data/itp-open.db` or that preview.
- **Risks:**
  - Day end by wall-clock arithmetic: `test_day_end_spring_forward` (2026-03-29 ends 2026-03-29 22:00 UTC),
    `test_day_end_fall_back` (2026-10-25 ends 23:00 UTC), `test_day_end_ordinary_day`; compare in UTC.
  - A post outlives its end: `test_post_gone_at_local_midnight` (a "Now" post made 23:30 local on 8 Dec is listed
    at 23:59:59 and not at 00:00:00 local; `purge_expired` then deletes it and its responses),
    `test_post_gone_at_window_end`, `test_window_rules` (end before start, end over, `24:00`, `7pm`, blank).
  - Duplicates: `test_one_open_post_per_player` (a second save keeps the id and one row; a raw second insert raises
    `IntegrityError`), `test_join_is_idempotent` (in twice: one row; out twice: no error),
    `test_cannot_join_own_or_ended_post`; `test_purge_skips_the_write_when_nothing_expired` (`board.write`
    monkeypatched to raise).
  - Badge and cleanup: `test_badge_counts_new_responses` (2, then 0 after `mark_seen`; out and in again: 1; an
    ended post: 0), `test_delete_account_drops_board_rows_and_contact`, `test_merge_drops_removed_players_board_rows`
    (remove's post with keep's response, remove's responses on keep's and a third post: afterwards only the third
    player's response on keep's post is left); `test_0003_upgrade_downgrade`, `test_0003_cascades_and_unique` (on
    the migrated file: deleting a post deletes its responses; a second post or response pair raises).
- **Stop if:** the upgrade needs to rebuild a table; `compare_metadata` reports a difference the model can't fix;
  anything needs a router or template change.

1. Models: `Player.contact: Mapped[str | None] = mapped_column(String(100))`. `GamePost` (`game_posts`): `player_id`
   FK `players.id` `ondelete="CASCADE"` with `UniqueConstraint("player_id", name="uq_game_posts_player")`,
   `starts_at` (None means "Now"), `ends_at` (`index=True`), `note: String(140) | None`, `created_at` and
   `updated_at` (`default=utcnow`); relationships `player` and `responses` (earliest first, then id;
   `passive_deletes=True`). `GameResponse` (`game_responses`): `post_id` FK `game_posts.id` and `player_id` FK
   `players.id`, both `ondelete="CASCADE"`, `UniqueConstraint("post_id", "player_id",
   name="uq_game_responses_post_player")`, `created_at`, `seen_at`; relationship `player`.
2. `0003_board.py` (`down_revision = "0002"`): upgrade `op.add_column("players", …contact…)` (a plain `ALTER`) and
   both tables with the named constraints and `ix_game_posts_ends_at`. Downgrade drops both tables, then the column
   in `batch_alter_table("players", recreate="always")` between copies of 0002's `_foreign_keys(False)` and
   `_check_foreign_keys()` (migrations don't import each other).
3. `app/domain/board.py`, pure, on aware datetimes in the local zone: `NOTE_MAX = 140`, `CONTACT_MAX = 100`;
   `BoardError(message, field=None)` like `auth.AuthError`; `clean_line(text, limit, field) -> str | None`
   (`" ".join(text.split())`, empty → None, too long → `BoardError(f"At most {limit} characters.", field)`);
   `parse_time(text) -> time | None` (exactly `HH:MM`, 00:00–23:59); `day_end(now)` =
   `datetime.combine(now.date() + timedelta(days=1), time(0), tzinfo=now.tzinfo)`, never `now + timedelta`;
   `window(now, when, start, until) -> tuple[datetime | None, datetime]`: `"now"` → `(None, day_end(now))`;
   `"later"`: no start → ("Pick a start time.", "start"); blank end → day end; bad end → ("Pick an end time, or
   leave it empty.", "until"); end ≤ start → ("The end must be after the start.", "until"); end ≤ now → ("That time
   is already over today.", "until"); other `when` → ("Pick now or a time.", None). Times combine with `now.date()`
   and `now.tzinfo` (fold 0 where the clocks jump). `when_text(starts, ends, now)`: the strings of spec "A post
   shows", with an en dash.
4. `app/services/board.py` (writes in `with write(db):`; `now` defaults to `utcnow()`; local time only through
   `timeutil.to_local`/`from_local`): `PostView(post, player, when, responders, mine, joined)` (frozen; responders
   earliest first, deleted ones left out). `purge_expired(db, now) -> int`: `select(exists()…ends_at <= now)` first,
   and only then a write that deletes them (responses by cascade). `save_post(db, settings, player, when, start,
   until, note, now=None)`: domain checks first, then in one write purge and update the player's row (responses
   kept) or insert one. `delete_post(db, player, now=None)`; `join(db, player, post_id, now=None)`: purge; missing or
   ended → `BoardError("That game is off.", "gone")`; own → `BoardError("You can't join your own game.")`; already
   in → nothing. `leave(db, player, post_id)` never raises. `own_post(db, player, now)`; `open_posts(db, settings,
   viewer, now, limit=None)`: `ends_at > now`, live posters, the viewer's own first, then `coalesce(starts_at,
   created_at)`, id, responders by `selectinload`. `mark_seen(db, player, now) -> bool`: writes only when there is
   something unseen.
5. `players.anonymise`: `row.contact = None`, deletes the player's `GamePost` and `GameResponse` rows (core
   `delete()`, like the tokens). Merge isn't changed: its reassignment loop must not move board rows.
6. `queries.Badges` gets `new_responses: int` (docstring too); `badges` counts unseen responses on the player's
   post with `ends_at > now`.

### U2. The board on /play and Home, the nav entry and the badge (sonnet + review) — **done**

- **Touches:**
  - New `app/web/board.py`; `app/main.py` (router imports 23, `include_router` 131–137), `app/web/deps.py`
    (`get_current_user` 29–47), `app/web/pages.py` (`home` 18–29).
  - New `app/templates/board/play.html`, new `app/templates/macros/board.html`, `app/templates/home.html` (after the
    rank card, 93), `app/templates/base.html` (topnav 39–45, header actions 46–64).
  - `app/static/css/app.css` (header badges 170–186; a new block after "Profile and settings" 909),
    `app/services/seed.py` (`seed` 66–124), `docs/design/README.md` (new § Up for a game? after § Home and
    leaderboard, l. 245).
  - Tests: new `tests/web/test_board.py`, `tests/web/test_base.py` (`test_active_nav_item` 120),
    `tests/test_cli.py` (`test_seed_creates_players_and_matches` 39).
- **Read:** `docs/spec.md` § Up for a game? (l. 167–206), § Pages intro and the Home row (l. 285–293), the Home
  bullet (l. 318); `docs/design/README.md` § Patterns, Badge (l. 84–91), § Home and leaderboard (l. 245);
  Decisions 32, 42, 44–50.
- **Check:** `uv run pytest -q tests/web/test_board.py tests/web/test_base.py tests/web/test_home.py
  tests/web/test_badges.py tests/web/test_errors.py tests/test_cli.py`, then the full check. Look at `/play` and Home
  at 390, 900 and 1440 px on a scratch database and port 8141 (as in G1), never 8137 or `data/itp-open.db`.
- **Done:**
  - Signed in, Home shows the strip and `/play` the form and every open post; signed out, neither page has a post
    and `/play` redirects to sign-in. Every board POST needs a sign-in and the Origin check.
  - The poster's header badge counts unseen "I'm in" responses, links to `/play`, and is gone on the `/play` page
    that marks them seen. An expired post is deleted by the next request of anyone.
  - At 900 px an admin with all three badges and "Play" in the nav has no horizontal scroll
    (`document.documentElement.scrollWidth <= innerWidth`); at 390 px the tab bar is unchanged.
- **Risks:**
  - Posts leak: `test_home_hides_posts_when_signed_out` (a note's text absent signed out, present signed in),
    `test_play_needs_sign_in` (GET → 303 `/auth/login?next=/play`; each POST signed out → 303, rows unchanged).
  - Forged POSTs: `test_board_posts_need_origin` (the four POSTs with `Origin: https://evil.example` → 403, rows
    unchanged); `test_back_is_allow_listed` (`back=home` → `/#post-<id>`, `back=//evil.example` → `/play…`).
  - Badge: `test_board_badge_counts_and_clears` (Ada posts, Bob and Cy are in: Ada's header says "2 players are in
    for your game" and links to `/play`; Home keeps it; the `/play` answer has none; out and in again → 1);
    `test_expired_post_deleted_on_next_request` (past `ends_at`, signed-out `GET /about` → row gone).
  - Pages: `test_join_gone_post_says_game_off`, `test_own_post_has_no_join_button` (and a crafted POST → 422),
    `test_post_form_error_on_its_field` (end before start: 422, `aria-invalid` on the end field only),
    `test_record_link_preselects` (`/matches/new?opponent=<Ada's id>` on Bob's `/play`),
    `test_board_links_use_root_path` (`ROOT_PATH=/pingpong`: every board `href` and `action` starts with it).
- **Stop if:** it needs a model change; the header can't fit at 900 px without dropping an item; the purge in
  `get_current_user` changes any existing test's result.

1. `deps.get_current_user`: `board.purge_expired(db, utcnow())` first, for every request (Decision 45).
2. `app/web/board.py` (`APIRouter(include_in_schema=False)`, `User = require_user`):
   - `GET /play` (`play`): if `board.mark_seen(...)`, recount `request.state.badges` as `matches.detail` does;
     render with `posts`, `own`, the form's values (the own post's local `HH:MM`, or `when="now"`), `error`,
     `error_field`, and `gone` from `?gone=1` (a `.flash` "That game is off.").
   - `POST /play` (`play_save`: `when`, `start`, `until`, `note`, `back`), `POST /play/delete` (`play_delete`),
     `POST /play/{post_id}/in` (`play_join`), `POST /play/{post_id}/out` (`play_leave`). A `BoardError` with
     field `gone` → 303 `/play?gone=1`; any other → 422, the `/play` page with the values and the error.
   - Success: 303 to `/` when `back == "home"`, else `/play`, plus `#post-<id>` while the post exists; the prefix
     from `request.scope["root_path"]`, like `players.settings_save`.
3. `macros/board.html` `post_card(view, back)`: `article.post#post-<id>` in a `.ds` card: avatar 40 and name
   (profile link), when (mono), note, the poster's contact line when set (escaped), "In:" avatars 28 with names;
   someone else's post: one form (`hidden back`) with "I'm in" or "Not anymore", and "Record a match"
   (`url_for('record') ~ '?opponent=' ~ id`); your own: a "Your post" tag and "Record with <name>" per responder.
4. `board/play.html` (`active = 'play'`): "Up for a game?", a form card `#post-form` (fieldset Now / Later today,
   `input[type=time]` start and end with the hint "Leave the end empty for the rest of the day", note
   `input[type=text][maxlength=140]`; errors as in `players/settings.html` with `error_p`, `aria-invalid` and
   `aria-describedby`; "Post" or "Update"), with a post a separate "Take it down" form (no dialog); then the posts,
   or "Nobody else is up for a game yet today."
5. `pages.home`: `posts = board.open_posts(db, settings, user, utcnow(), limit=3) if user else None`; `home.html`
   after the rank card: `section` "Up for a game?" with a `.section-head` link to `play`, the cards with
   `back="home"`, or a line with a link to post one; nothing when `posts` is None.
6. `base.html`: "Play" after "Home" in the top nav for `current_user` only (`aria-current` when `active ==
   'play'`); after the new-matches badge, `a.badge-link` to `play` with `span.badge.badge-board` and the
   `aria-label` "1 player is in for your game" / "N players are in for your game". `app.css`: `.badge-board`
   (`--table` fill, `--paper` numerals) by `.badge-admin`; card, strip and form in the new block. If 900 px
   overflows, narrow the `.topnav` gap up to 1099 px; nothing else.
7. Seed: after the rebuild, without `rng` (the matches stay the same), "Now" posts for the first two seeded players
   with short notes, the third player in on the first; `test_seed_creates_players_and_matches` counts 2 and 1.
8. Design README § Up for a game?: a few lines on the card, strip, form and badge as built.

### U3. How to reach me, on /me and profiles, and the privacy page (sonnet + review) — **done**

- **Touches:**
  - `app/services/players.py` (new `update_contact` after `update_profile` 22–51), `app/web/players.py`
    (`_settings_page` 34–48, `profile` 51–60, `settings_form` 63–67, new `contact_save` after `settings_save` 70–92).
  - `app/templates/players/settings.html` (new section after "Your look", 9–38),
    `app/templates/players/profile.html` (head card 26–45), `app/templates/privacy.html` (11–31).
  - `app/services/seed.py` (`seed` 66–124), `app/static/css/app.css` ("Profile and settings" 909–939, if needed),
    `docs/design/README.md` (§ Profile and settings, l. 149).
  - Tests: new `tests/services/test_contact.py`, `tests/web/test_players.py`, `tests/web/test_errors.py`
    (`test_privacy_page` 176), `tests/test_cli.py`.
- **Read:** `docs/spec.md` the Settings, How to reach me and Profile bullets of § Players and sign-in (l. 54–78),
  the Privacy row of § Pages (l. 305); Decisions 36, 42, 51.
- **Check:** `uv run pytest -q tests/services/test_contact.py tests/web/test_players.py tests/web/test_errors.py
  tests/test_cli.py`, then the full check. Look at `/me` and a profile at 390 px, signed in and out, on a scratch
  database and port 8141.
- **Done:**
  - `/me` saves, changes and clears the line; a refusal is 422 with the error on the field. A profile shows it to
    signed-in viewers only; the signed-out answer doesn't contain it.
  - `/privacy` lists the contact line and the board's posts and responses, who sees them and when posts are
    deleted, and no longer says the app has no way to contact you.
- **Risks:**
  - Leak: `test_contact_hidden_when_signed_out` (absent from the profile signed out, present signed in, absent
    for a deleted player).
  - Markup or links from the text: `test_contact_is_escaped_and_not_linked` (`<b>x</b> https://evil.example` shows
    as `&lt;b&gt;x&lt;/b&gt;` and no `href` contains it).
  - Cleaning: `test_contact_cleaned_and_limited` (`"  Room\n 4.12 "` → `"Room 4.12"`; 101 characters →
    `AuthError` with field `contact`, nothing saved; `""` → None), `test_contact_form_error_on_its_field` (422,
    `aria-invalid` on `#contact` only).
  - `test_contact_needs_origin` (cross-site POST → 403, unchanged); `test_privacy_page` gains the needles "How to
    reach me", "Up for a game?" and "end of the day".
- **Stop if:** it needs a model change; the privacy wording would need to promise more than spec § Up for a game?
  says about deletion.

1. `players.update_contact(db, player, text) -> Player`: `board.clean_line(text, board.CONTACT_MAX, "contact")`,
   its `BoardError` re-raised as `AuthError(str(err), "contact")`; one write. The env admin may set it too.
2. `POST /me/contact` (`contact_save`, field `contact`): a refusal renders the settings page with 422; success
   303 to `/me?saved=contact#contact-h`. `_settings_page` passes `contact` (the stored value, or the one sent) and
   `contact_error`; `settings_form` sets `contact_saved` for `saved == "contact"`.
3. `settings.html`: a section "How to reach me" (`aria-labelledby="contact-h"`) after "Your look":
   `input#contact[name=contact][type=text][maxlength=100][autocomplete=off]`, hint `#contact-hint` "Optional: an
   office number, a chat handle. Only signed-in players see it, on your profile and your posts. Nothing is sent
   to it."; the error on the field as in the look form; "Saved." for `contact_saved`; button "Save".
4. Profile: `profile` passes `show_contact = user is not None and not player.is_deleted and bool(player.contact)`;
   the head card then has `p.pf-contact` "How to reach me: …", plain `{{ }}` (never `|safe` or `|urlize`).
5. `privacy.html`: "What is stored" gets "How to reach me" (optional, written by you, shown only to signed-in
   players, nothing is sent to it) and "Up for a game?" (your post's time and note and who is in; seen only by
   signed-in players; deleted when the post ends, at the latest at the end of the day); "Nothing else" says ITP
   Open sends no messages, no email and no notifications. "Who can see it" and "Deleting your data" say the same
   about posts, responses and the contact line.
6. Seed: a contact line for the first three seeded players ("Room 4.12", "@ada on Mattermost", "Office 2.07,
   mornings"), without `rng`; `test_seed_creates_players_and_matches` counts 3.
7. Design README § Profile and settings: one sentence on the contact line and its settings section.

## Breaking changes

None; the repository has no released version. For development databases: `0002` (A3) drops every email and old
sign-in link, and existing players have no password until `reset-link` (A4) gives them one; reseeding is simpler.
P1 renames the default database file to `data/itp-open.db` and the session cookie to `itp_open_session`: move
`data/spin.db` (with its `-wal` and `-shm` files) or reseed, and sign in once more. Nobody runs the app yet, so
there is no migration note for deployments.
U1's `0003` only adds a column and two tables: a development database needs `uv run alembic upgrade head` (or a
reseed) before the app starts on it again, since every query of `players` reads `contact`.

## Not verified

- The Check commands name test files that their tickets create, so only `uv sync` and `uv run pytest` could be
  dry-run while planning (pytest reports no tests). F1 sets up ruff and the first real tests.
- Alembic and Pillow on Python 3.14 haven't been installed yet. F1 installs Alembic; W6 runs Pillow.
- `docker build` hasn't run, because the daemon was stopped. X1 runs it, or reports that it couldn't.
- The GitHub workflows can only run once a GitHub remote exists. X1 lints them; the first tag push proves them.
- The QR codes haven't been scanned with a phone, and the iPhone home-screen app's separate cookies are taken
  from the user, not tried. A4's report asks the user to scan the poster and an invite; Z1 lists what's left.
- Dropping `players.email` with its unnamed unique constraint in SQLite batch mode hasn't been run (Finding 9);
  A3 does it first and stops if it fails.
- The cross-page view transitions and the `mask-image` halftone are verified only in Chrome; Safari and Firefox
  get a plain navigation and must still look right.
- The image has never been pushed as `ghcr.io/<owner>/itp-open` (P1); the first tag push creates that package.
  `docker compose config` on the example needs an `.env`, so P1 can't validate the compose file that way.
- G1's lifespan hasn't run under uvicorn or in the container; its Check starts uvicorn once on a scratch database
  and port 8141. Whether FastAPI 0.165 still runs a `lifespan` under `TestClient` used as a context manager is
  assumed from the `client` fixture, not tried; G1 stops if it doesn't.
- U1's day ends were worked out with `zoneinfo` for Europe/Berlin while planning (2026-03-29 ends at 22:00 UTC,
  2026-10-25 at 23:00 UTC), not run against the app; U1's domain tests pin them.
- Whether the header fits at 900 px with "Play", "Admin" and three badges hasn't been measured; U2 measures it and
  narrows the nav gap if needed (Decision 49).
- The purge in `get_current_user` adds one indexed `EXISTS` read to every page; its cost is assumed small, not
  timed. `test_purge_skips_the_write_when_nothing_expired` shows it takes no lock when nothing ended.

## Questions for you

1. ~~Who should be the first admin at launch?~~ Answered by 43: the admin from `ADMIN_NAME` and
   `ADMIN_PASSWORD`, which G1 adds; `make-admin <name>` stays as the alternative. Which name and password you set
   on your instance is yours to choose (below).
2. ~~The GitHub repository name and owner~~: answered by 35. The image is `ghcr.io/<owner>/itp-open`, named in
   `release.yml`; the repository keeps its name until you rename it (below).
3. ~~Rename beyond the user-facing name?~~ Answered by 35: everything becomes `itp-open` in P1; no migration note,
   since nobody runs the app yet.
4. ~~The institute's rules for the ITP logo~~: closed by 37; you're not pursuing them, and the logo stays.
5. ~~Should changing or resetting a password sign out other devices?~~ Closed by 38: no.
6. ~~Should the poster link expire?~~ Closed by 39: no; it works until an admin renews it.

7. Should a "Now" post end sooner than midnight, say after two hours? Your rule 3 makes it last the rest of the
   day; U1 does that (Decision 45).
8. Should changing a post's time clear the "I'm in" list? U1 keeps it (Decision 47).
9. On phones `/play` is reached only from Home's strip and the badge (Decision 49). Would you rather swap a tab bar
   entry (say Awards) for "Play"?

Reserved for you, outside the tickets:

- Rename the GitHub repository if you want (`table-tennis` today). GitHub redirects the old URL; afterwards update
  the OCI `source` label in `Dockerfile` and the repository links in `README.md`.
- After the first release, make the new `itp-open` package on GHCR public (Decision 23) and delete any old
  `table-tennis` package if one was pushed.
- Set `PRIVACY_CONTACT` on your instance to your name and how to reach you (Decision 36).
- After G1, set `ADMIN_NAME` and a strong `ADMIN_PASSWORD` in your instance's `.env` (Decision 43).
- After U1, run `uv run alembic upgrade head` on your development database (`data/itp-open.db`) and restart the
  preview on port 8137, or reseed; until then the preview fails on the missing `players.contact`.
- After P1, stop the preview on port 8137 and `mv data/spin.db data/itp-open.db` (with `-wal` and `-shm`), or
  reseed; the renamed cookie signs you out once.
