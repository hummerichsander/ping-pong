# ITP Open (package `spin-physics`)

Table-tennis ladder: FastAPI, SQLAlchemy, SQLite, Jinja with htmx. Behaviour is in `docs/spec.md`, the look in
`docs/design/README.md`; code that deviates updates them in the same commit. Plan: `docs/plans/spin-physics-v1.md`.

## Commands

- Check (the whole suite takes seconds): `uv run ruff check . && uv run ruff format --check . && uv run pytest -q`.
  Ignore the pyenv `VIRTUAL_ENV` warning. While working, run a subset such as `uv run pytest -q tests/domain -x`.
- Dev data: `DEBUG=1 uv run python -m app.cli seed --reset`; run `DEBUG=1 uv run uvicorn app.main:create_app
  --factory --reload`. Look at each new page at 390 px and at 1440 px wide.

## Layers

- `app/domain/` is pure: no SQLAlchemy, no FastAPI, no I/O. `app/services/` is database plus domain. `app/web/` is
  thin routers that call services. Templates get plain values and models, never sessions. `tests/` mirrors `app/`.
- Matches and games are the only entered facts. `services.ledger.rebuild(db, settings)` rewrites `RatingChange`,
  `PlayerAward` and the derived `Player` columns (`rating`, `matches_played`, `wins`, `losses`, `streak`,
  `best_streak`); nothing else writes them. It runs inside every match write.
- Every service that changes data does it under `with WRITE_LOCK, db.begin():`, calls `rebuild` when matches
  changed, and returns plain results.
- Nothing is emailed. Players register only through a QR join link and sign in with name and password.

## Rules

- Python 3.12 or newer syntax; type hints on public functions; docstrings on services and domain functions.
- No new dependencies, no CDN, no frontend build, no new JS libraries. Never edit `app/static/js/htmx.min.js`, the
  fonts or `docs/design/mockups`.
- CSS lives in `app/static/css/app.css`; inline `style` only for per-item values (widths, colours, delays).
- The database stores naive UTC (`timeutil.utcnow()`); anything local goes through `timeutil.to_local(dt, settings)`.
- Templates build every link with `url_for(...)`, static files with `url_for('static', path=...)`, also in `hx-*`
  attributes, so `ROOT_PATH` works. `BASE_URL` appears only in QR and reset links and the Origin check.
- Every unsafe method passes the Origin check; `deps.require_user` redirects to sign-in, `deps.require_admin`
  answers 404. Admins are `Player.is_admin`.
- Schema changes need an Alembic migration; don't autogenerate one on the side. Tests build tables with
  `create_all`, and one test checks that `alembic upgrade head` matches the models.
- Tests: `tests/conftest.py` provides `settings`, `app`, `client`, `db` and `login(client, name, admin=...)`;
  `tests/factories.py` makes players and matches.
- Releasing: `git tag vX.Y.Z && git push --tags` builds the image in CI.
