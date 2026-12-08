# ITP Open

An independent, community-run table-tennis ladder for players at the Institute for Theoretical Physics Heidelberg. The
institute doesn't run, host or provide it. Players register by scanning a QR code, sign in with their name and a
password, record singles matches with a live rating preview, and dispute or withdraw them within 48 hours. Ratings
(Elo), tiers, awards, semester views and statistics are replayed from the match history after every write, so a voided
or corrected match changes everything downstream. There is no email: badges tell players about new matches and admins
about disputes.

The behaviour is in [`docs/spec.md`](docs/spec.md), the look in [`docs/design/README.md`](docs/design/README.md).
The GitHub repository is still called `table-tennis`; renaming it is the owner's job, and GitHub redirects the old URL.

Stack: FastAPI, SQLAlchemy and Alembic on SQLite (one process), Jinja templates with htmx and a little vanilla JS.
There is no frontend build.

## Local development

You need Python 3.12 or newer (3.14 is what CI and the image use) and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
export DEBUG=1                                  # fixed secret key, the /_styleguide page
uv run python -m app.cli seed --reset           # 14 demo players, 300 matches
uv run uvicorn app.main:create_app --factory --reload
```

Open <http://localhost:8000>. Seeded players have no password. (With `ADMIN_NAME` and `ADMIN_PASSWORD` set, restart
the app after `seed --reset`, which removes that account until the next start.) To sign in as one, print a reset link, open it and
choose a password:

```sh
uv run python -m app.cli reset-link "<player name>"
```

To register as a new player, open the link from `uv run python -m app.cli poster-link`. `make-admin <name>` makes a
player an admin. Checks:

```sh
uv run ruff check . && uv run ruff format --check . && uv run pytest -q
```

## Configuration

Every setting is an environment variable (or a line in `.env`). The full table, with defaults, is in
[`docs/spec.md`, Configuration](docs/spec.md#configuration), and [`.env.example`](.env.example) lists them all with
comments. A mail server is not needed: the app sends no email. Outside `DEBUG`, `SECRET_KEY` is required and
`BASE_URL` must be the public URL including any sub-path. `ADMIN_NAME` and `ADMIN_PASSWORD` (both or neither) name
a global admin that the app creates and keeps in step with them on every start; see Deployment.

## Deployment

1. Copy `docker-compose.example.yml` to `docker-compose.yml` and `.env.example` to `.env`. Set `BASE_URL` and a
   `SECRET_KEY` (`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`). Also set `ADMIN_NAME` and
   `ADMIN_PASSWORD` (a strong password, generated the same way), which make the first admin. Then `docker compose up -d`. The
   image is `ghcr.io/hummerichsander/itp-open` (tags `X.Y.Z`, `X.Y`, `latest`; linux/amd64 and linux/arm64). The
   container serves plain HTTP on port 8000, migrates the database at start, and keeps it in the `/data` volume
   (the container user is uid 10001; a bind mount must be writable by it).
2. Put a reverse proxy in front that terminates TLS and sends `X-Forwarded-For` and `X-Forwarded-Proto`. The app
   builds QR codes and reset links from `BASE_URL`, and checks the `Origin` of every form post against it. If the
   app lives under a sub-path, set `BASE_URL=https://example.de/pingpong` and `ROOT_PATH=/pingpong`, and let the
   proxy strip the prefix. Uvicorn trusts forwarded headers from `FORWARDED_ALLOW_IPS` (default `*`, which is fine
   when only your proxy can reach the port; the example compose file binds it to 127.0.0.1).
3. Sign in at `BASE_URL` with `ADMIN_NAME` and `ADMIN_PASSWORD`. (The alternative without them: the first player
   opens the link printed by `docker compose exec itp-open python -m app.cli poster-link`, registers, and is made
   admin with `docker compose exec itp-open python -m app.cli make-admin "<name>"`.)
4. Then the admin opens `/admin` and prints the table poster. Anyone who scans it can register. "Renew" replaces
   the poster and stops the old one working. Players can also invite a colleague from `/me` (a single-use link,
   valid for 15 minutes).

### Forgotten passwords

An admin makes a reset link on `/admin` (also shown as a QR code to scan off the admin's phone) or runs
`docker compose exec itp-open python -m app.cli reset-link "<name>"`. The link works once, for 7 days. The admin
from `ADMIN_NAME` has no reset link: edit `ADMIN_PASSWORD` in `.env` and restart the app.

### Backup

`python -m app.cli backup DEST` copies the SQLite database with SQLite's online backup API, so the copy is valid
while the app is writing. Nightly from cron:

```sh
0 3 * * * cd /srv/itp-open && docker compose exec -T itp-open python -m app.cli backup /data/backups/itp-open-$(date +\%F).db
```

Copy `/data/backups` off the machine, for example with `docker compose cp`. The command refuses to overwrite an
existing file, so prune old backups yourself. To restore, stop the container and put the file back as
`/data/itp-open.db`. Ratings can always be recomputed with `python -m app.cli rebuild`.

## Releasing

CI runs ruff and pytest on every push. A tag `vX.Y.Z` runs the checks again, builds the multi-arch image and pushes
it to GHCR:

```sh
git tag v0.1.0 && git push --tags
```

## Known gaps

These were never run or seen, because they need a real phone, browser or GitHub:

- The QR codes (poster and invite) have not been scanned with a phone. Scan both once after the first deployment.
- On an iPhone, a home-screen app keeps its own cookies, separate from Safari. The onboarding page says so; it has
  not been tried on a device.
- The GitHub workflows (`ci.yml`, `release.yml`) have not run: they were linted, but the first push and the first
  tag prove them. The multi-arch (arm64 under QEMU) image build is likewise unproven; only a local build was run.
- The cross-page view transitions and the halftone `mask-image` were checked only in Chrome. Safari and Firefox get
  a plain page change and should look right, but nobody has looked.
- Pillow was only needed once, to make the icons; `scripts/make_icons.py` is run with `uv run --with pillow`.
