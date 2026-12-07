# Spin Physics v1 — the whole app

Base commit `690d535`, branch `main`. Proposed 2026-12-07. Based on the UI and backend design agreed in conversation
with the user: the mockups in `docs/design/mockups/`, the design system in `docs/design/README.md`, and the product
spec in `docs/spec.md`. The repo is new: there's nothing to break, and there are no breaking changes.

Run a ticket with `/run-ticket docs/plans/spin-physics-v1.md <ID>` in a fresh session; review tickets marked
`+ review` with `/review-ticket docs/plans/spin-physics-v1.md <ID>` on a stronger model.
`ticket.py status docs/plans/spin-physics-v1.md` shows what's done and what's next.

## Goal

- **Done means:** a Docker image built from a `v*` tag runs the whole app as `docs/spec.md` describes. Players at
  the institute sign in by emailed link (or by an admin or CLI link when there's no mail server), record singles
  matches with a live rating preview, and dispute or withdraw them. Ratings, tiers, awards, semester views and
  statistics come only from replaying the match history. Every page in spec § Pages exists, is mobile first, and
  looks like the mockups.
- **Confirmed by:** `uv run ruff check . && uv run ruff format --check . && uv run pytest -q` is green; the CI
  workflow is green; with `DEBUG=1`, the seeded app renders every page at 390 px and 1440 px wide. A walkthrough
  works: request a link and read it from the log, onboard, record a 3–1, see the rating change and the ball burst,
  dispute as the opponent, void as admin, and see the ratings go back. `docker build` succeeds and `/healthz`
  answers in the container.
- **Out of scope:** doubles, German, passkeys or passwords, push notifications, offline PWA, Postgres or several
  app instances, rating decay, tournaments, and a JSON API beyond the htmx fragments.

## Findings

The work is new. The facts the tickets rely on:

| # | Finding | Evidence | Ticket |
|---|---|---|---|
| 1 | Scaffold only: `pyproject.toml` with FastAPI, uvicorn, Jinja2, SQLAlchemy, pydantic-settings, itsdangerous, python-multipart, tzdata; dev deps pytest and httpx; `package = false` | code | F1 |
| 2 | `uv run` uses Python 3.14.0 and installs FastAPI 0.165.2 and SQLAlchemy 2.1.10. A `VIRTUAL_ENV` warning from pyenv is harmless | reproduced | F1 |
| 3 | Fonts (Fraunces, Instrument Sans, JetBrains Mono), `htmx.min.js` 2.0.11, parrot GIFs and stills, and `paper-grain.png` are already in `app/static/` | reproduced | F2 |
| 4 | `app/static/css/fonts.css` uses absolute `/static/fonts/` URLs, which break under `ROOT_PATH` | code | F2 |
| 5 | Docker is installed, but its daemon wasn't running when this plan was made | reproduced | X1 |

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
  - The router sends email after the commit, through `BackgroundTasks` and `request.app.state.mailer`.
- **Time:**
  - The database stores naive UTC (`timeutil.utcnow()`).
  - Everything local (display, awards by hour, semesters, "one day") goes through `timeutil.to_local(dt, settings)`
    in `TIMEZONE`.
- **URLs:**
  - Templates build every link with `url_for(...)` and static files with `url_for('static', path=...)`, including
    in `hx-*` attributes. No hard-coded `/…` paths, so a `ROOT_PATH` works.
  - `BASE_URL` (including any sub-path) is used only in emailed links and the Origin check.
- **Security:**
  - The session cookie is Starlette `SessionMiddleware`, holding `session["pid"]`.
  - Every unsafe method passes the Origin check middleware.
  - `deps.require_user` redirects to sign-in; `deps.require_admin` answers 404.
- **Tests:**
  - `tests/conftest.py` provides `settings` (temporary SQLite file, `DEBUG=true`, `BASE_URL=http://testserver`)
    and `app` (tables from `Base.metadata.create_all`).
  - It also provides `client` (sends `Origin: http://testserver`) and `db`. A1 adds `mailer` (a `FakeMailer`)
    and `login(...)`.
  - `tests/factories.py` makes players and matches.

Done, for every ticket: its Done line holds; its Check passes; `docs/spec.md` and `docs/design/README.md` say what
the code does; its heading is marked done in the ticket's own commit.

## How to execute

1. Checks: `uv run ruff check . && uv run ruff format --check . && uv run pytest -q` (the full suite takes seconds).
   While working, run a subset such as `uv run pytest -q tests/domain -x`. Ignore the pyenv `VIRTUAL_ENV` warning.
2. Migrations: only D1 creates one. A later ticket that needs a model change stops and asks; it doesn't
   autogenerate a migration on the side.
3. Rules:
   - Python ≥ 3.12 syntax; type hints on public functions; docstrings on services and domain functions.
   - Dependencies are exactly those in Decision 19. No CDN, no frontend build, no new JS libraries.
   - CSS lives in `app/static/css/app.css`. Inline `style` only for per-item values (widths, colours, delays).
   - Never edit `app/static/js/htmx.min.js`, the fonts or the mockups.
4. UI tickets (F2, F3, A1, W1–W6):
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
F1 ─ D2 ─ D3 ─ D1 ─ D4 ─ D5 ─ F2 ─ F3 ─ A1 ─ W1 ─ W2 ─ W3 ─ W4 ─ W5 ─ W6 ─ X1 ─ R1 ─ Z1
```

D2 and D3 are pure and could run in parallel with each other. Everything from D1 on shares `app/main.py`,
`app/cli.py`, `app/services/queries.py`, `app/static/js/app.js` or the templates, so it runs in sequence.
The whole plan runs in this order: F1 D2 D3 D1 D4 D5 F2 F3 A1 W1 W2 W3 W4 W5 W6 X1 R1 Z1

## Decisions taken; say if you want otherwise

1. **Semesters only change the view** (proposed): Elo carries on; there's a "this semester" leaderboard (rating
   gained), plus an archive computed from `RatingChange`. Boundaries are 1 Apr / 1 Oct, configurable. Rejected:
   soft resets, which feel punishing in a small group, and a stored archive, which would go stale on rebuild.
2. **Public, read-only pages** (your decision); signing in is only needed to record, dispute or change settings.
3. **University domains only** (your decision): `ALLOWED_EMAIL_DOMAINS=uni-heidelberg.de`, subdomains included.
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
    `get_current_user` skips deleted players.
12. **Admins come from `ADMIN_EMAILS`**, with nothing stored. The first admin signs in with
    `python -m app.cli login-link`.
13. **Mail:** `SmtpMailer` when `SMTP_HOST` is set; otherwise `LogMailer` logs the whole message at WARNING, so
    links show up in the container log. Rejected: a mail service SDK, which ties the app to one provider.
14. **Tests build tables with `create_all`**; one test checks that `alembic upgrade head` matches the models.
15. **Avatar SVG pattern and clip path are defined once per page** in a hidden sprite in `base.html`. Rejected:
    ids per avatar, which duplicate across the page and break when the first copy is hidden.
16. **The screens that weren't mocked up are designed in their tickets** (your decision), from the design system;
    the user reviews them in the running app.
17. **The leaderboard toggle is "All time / This semester"**, replacing the mockup's "This month" (follows from 1).
18. **Python 3.14** locally and in the image (`python:3.14-slim`); `requires-python = ">=3.12"`.
19. **Dependencies:** the existing ones plus `alembic` (runtime) and `ruff` (dev). Icons are made once with
    `uv run --with pillow` and committed. The CLI uses `argparse`. Rejected: Typer, WTForms and a charting
    library; SVG charts come from Jinja macros.
20. **`BASE_URL` includes any sub-path; `ROOT_PATH` is the prefix the proxy strips.** The container serves plain
    HTTP on port 8000 and trusts forwarded headers from `FORWARDED_ALLOW_IPS` (default `*`, because only the
    user's proxy reaches it).
21. **Awards are earned once each and recomputed on every rebuild**, so voiding a match can take an award away.
22. **Admin merge is refused when the two players have played each other**, because those matches would become
    self-matches.
23. **Images are public on GHCR** (your decision), tagged `X.Y.Z`, `X.Y` and `latest`, for linux/amd64 and
    linux/arm64.
24. **The app is called "ITP Open"** (your decision): every user-facing "Spin Physics" goes, and the header shows
    the institute's ITP logo with the O as the orange ball (R1). The Python package `spin-physics`, the image and
    GHCR path, the repository, the database file `spin.db` and the compose service `spin` keep their names for
    now (Questions for you, 3).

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

### Z1. README, CLAUDE.md, final walkthrough (sonnet)

- **Touches:** new `README.md`, new `CLAUDE.md`, `docs/spec.md`, `docs/design/README.md`.
- **Read:** this plan's Goal and "Not verified".
- **Check:** the full check, plus the walkthrough from the Goal's "Confirmed by", run by hand against
  `DEBUG=1` with `LogMailer`.
- **Done:**
  - The README covers what the app is (ITP Open, Decision 24), local development (`uv sync`, seed, run), configuration (linking the spec
    table), deployment (pull the image, compose, the reverse proxy needs `BASE_URL`/`ROOT_PATH` and forwarded
    headers, first admin via `docker exec … python -m app.cli login-link`), nightly backup by cron, and releasing
    (`git tag v0.1.0 && git push --tags`).
  - `CLAUDE.md` holds the How-to-execute rules and the layer rules from the Brief, in under 40 lines.
  - Every "Not verified" item is resolved or listed in the README as a known gap.

## Breaking changes

None; the repository has no released version.

## Not verified

- The Check commands name test files that their tickets create, so only `uv sync` and `uv run pytest` could be
  dry-run while planning (pytest reports no tests). F1 sets up ruff and the first real tests.
- Alembic and Pillow on Python 3.14 haven't been installed yet. F1 installs Alembic; W6 runs Pillow.
- `docker build` hasn't run, because the daemon was stopped. X1 runs it, or reports that it couldn't.
- The GitHub workflows can only run once a GitHub remote exists. X1 lints them; the first tag push proves them.
- Real SMTP delivery to university inboxes hasn't been tested. `SmtpMailer` is unit-tested against a fake
  `smtplib.SMTP`, and the README lists it as a known gap until institute IT decides.
- The cross-page view transitions and the `mask-image` halftone are verified only in Chrome; Safari and Firefox
  get a plain navigation and must still look right.

## Questions for you

1. Who should be in `ADMIN_EMAILS` at launch? It only matters for deployment, not for the tickets.
2. The GitHub repository name and owner, for the OCI source label and the GHCR image name. Until then X1 uses
   `ghcr.io/${{ github.repository }}`, which needs no decision.
3. Rename beyond the user-facing name (R1)? The Python package `spin-physics` (`pyproject.toml`, `uv.lock`), the
   image and GHCR path, the repository, `spin.db` and the compose service `spin` keep their names until you
   decide. Renaming `spin.db` would also need a migration note for running deployments.
4. The ITP logo is the institute's official logo, used unaltered in the header (`app/static/img/itp-logo.svg`).
   Whether the institute's rules allow it in this app (and whether someone must approve) isn't settled; R1 ships
   it, and the logo can be swapped out before launch if the answer is no.
