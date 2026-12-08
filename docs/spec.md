# ITP Open — product spec

An independent, community-run table-tennis ladder for players at the Institute for Theoretical Physics Heidelberg.
The institute doesn't run, host or provide it: whoever runs an instance is its operator and is named on the privacy
page (`PRIVACY_CONTACT`). The name and the ITP logo in the header are the tournament pun and stay. English only.
This document says what the app does; `docs/design/README.md` says how it looks. Code that deviates updates this
file in the same commit.

## Players and sign-in

- There is no email anywhere. Players register by scanning a QR code and sign in with their player name and a
  password.
- **Registration** works only through a join link, `/join?t=…`, which the QR codes hold. QR codes are inline SVG
  made by `segno`. There are two kinds:
  - **Table poster:** an admin prints it from `/admin` (`GET /admin/poster`, a printable page with one large QR
    code). Its link works for any number of registrations until an admin renews it (`POST /admin/poster/renew`,
    behind a confirm dialog); renewing makes the old poster stop working at once. The poster's token is the only
    one stored readably, since it hangs on a wall anyway, so the page can be printed again at any time.
    `python -m app.cli poster-link [--renew]` prints the same link.
  - **Invite:** any signed-in player presses "Invite a colleague" on `/me` (`POST /me/invite`), which shows a new
    QR code with its link. It works for one registration, and only if it is scanned within 15 minutes. The new
    player's `invited_by` is the inviter.
- Tokens are 32 random bytes, URL-safe; apart from the poster's, only their SHA-256 is stored. `GET /join?t=…`
  with a valid token keeps it in the session (one hour) and redirects (303) to onboarding, `/auth/welcome`; it
  uses nothing up. An unknown, used, expired or renewed token answers 400 with a page that says to scan the poster
  or ask a player for a new invite. A visitor who is already signed in is sent to `/`.
- Onboarding asks for a display name (2–24 characters, unique ignoring case, not "Former player"), a ball colour,
  a face and a password (typed twice). Only then is the player created, and an invite is used up in the same
  transaction, so a second registration with it fails. The 15 minutes are checked when the code is scanned, not
  again when the form is sent. Onboarding says once that an app added to the iPhone home screen keeps its own
  cookies, so you sign in there once more with your name and password. A refused form answers 422 with the
  error in the field it concerns (name, password or the repeat; `aria-invalid` and `aria-describedby`), or above
  the button when it concerns none (the avatar).
- **Sign-in** (`/auth/login`) is by player name and password. The name is compared like `name_key`: spaces trimmed
  and collapsed, case ignored. Renaming yourself changes the name you sign in with. An unknown name and a wrong
  password get the same answer (422). Failed attempts are limited in memory: 5 per name and 20 per client IP per
  15 minutes; over a limit the form answers 429 without checking the password. Successful sign-ins don't count.
  A player without a password can only get in through a reset link.
- **Passwords:** 8 to 256 characters, no other rules, kept exactly as typed. Only an Argon2id hash is stored
  (`argon2-cffi` defaults); it is rehashed at sign-in when those defaults change.
- **Session:** a signed cookie (`HttpOnly`, `SameSite=Lax`, `Secure` when `BASE_URL` is https) that holds the
  player id and lasts `SESSION_DAYS` (365). Every page a signed-in player opens renews it. Changing or resetting a
  password doesn't sign out other devices.
- **Forgotten password:** an admin creates a reset link for a player on `/admin` (`POST /admin/resets`), or
  `python -m app.cli reset-link <name> [--days 7]` prints one. It is valid 7 days and works once; only its SHA-256
  is stored, and creating one deletes that player's older unused reset links. The admin page shows it once, with
  a copy button and as a QR code, in the answer to the `POST` itself rather than after a redirect, so the link
  never appears in a URL (reloading that page asks the browser to send the form again, which makes a new link). `GET /auth/reset?t=…` shows a form for the new password (typed twice) and
  doesn't use the link up; the `POST` sets the password, uses the link and signs in. An unknown, used or expired
  link, or one for a deleted player, answers 400.
- After onboarding or a password reset the player is signed in and lands on `/`. `?next=` is carried only by the
  sign-in form, and only accepts a path on this site (one leading `/`, no `//`, no backslash); anything else
  means `/`.
- A player can edit name, colour and face, change the password, invite a colleague and delete their account.
  Settings (`/me`, sign-in needed): name (same rules as onboarding), colour and face; "Change password" (`POST
  /me/password`: the current password and the new one twice; a wrong current password answers 422, and after 5 of
  them per player in 15 minutes the form answers 429 without checking it, like sign-in); "Invite a colleague"; "How
  to reach me" (below); sign-out; account deletion. As on onboarding and the reset form, a refusal shows its error
  in the field it concerns (the name; the current password, the new one or the repeat; the contact line), or above
  the form's button when it concerns none (the avatar, the 429). For the admin from the environment (below), `/me`
  shows the name read-only with the note that the server sets it, and notes instead of "Change password" and "Delete
  account"; colour and face stay editable, and so does the name's case and spacing (the same `name_key`).
- **How to reach me** (`players.contact`, optional): a free-text line such as an office number or a chat handle,
  saved in its own form on `/me` (`POST /me/contact`, then 303 to `/me?saved=contact`). It is trimmed, runs of
  whitespace (line breaks too) become one space, and it may be at most 100 characters after that (otherwise 422 on
  the field); empty clears it. It is plain text: always escaped, never turned into a link. It is not an email field
  and nothing is ever sent to it. Only signed-in players see it, on the player's profile and on their posts on the
  board (Up for a game?); for signed-out visitors it isn't in the page at all.
- Deleting anonymises the account: `deleted_at` is set, the name becomes "Former player" and `name_key` the
  placeholder `former-{id}` (so any number of accounts can be deleted), and the password hash, the admin flag, the
  "how to reach me" line, the player's reset links, the unused invites they made, their post on the board (with its
  responses) and their "I'm in" responses on other posts are removed. The browser is signed out. The matches stay,
  so nobody else's rating changes. The old profile URL keeps working: it shows "Former player" (cream, sleepy
  avatar), their rating history and matches.
- Profile (`/players/{id}`, public): avatar, tier, rank (or "Visiting researcher"), rating, points to the next
  tier, rating chart (rating after each counted match, led by the start rating, over tier bands), W–L, current
  and best streak, win rate, **nemesis** and **favourite opponent**, head-to-head table (counted matches only,
  most recently played first), the award shelf (all awards, locked ones greyed with the way to earn them) and
  the 8 latest matches of any status. Nemesis is the opponent with the lowest win rate among those played at
  least 3 times and lost to more often than beaten; favourite is the highest win rate among those played at
  least 3 times and beaten more often than lost to; either is absent if nobody qualifies. Signed-in viewers also
  see the player's "how to reach me" line, when there is one.
- **Admins** are the players whose stored `is_admin` flag is set. The first admin is the admin from the
  environment (below); without one, `python -m app.cli make-admin <name>` makes a registered player an admin. On
  `/admin`, admins make other players admins and revoke admin rights (`POST /admin/admins`), but nobody can revoke
  their own, so there is always at least one admin. A grant or revoke redirects (303) to `/admin?granted=<id>` or
  `?revoked=<id>`, which shows the confirmation, so reloading doesn't send the form again; a refusal answers 422
  with the form.
- **Admin from the environment:** `ADMIN_NAME` and `ADMIN_PASSWORD` (optional, set together) name one global
  admin. One without the other, a name that breaks the name rules (2–24 characters, not "Former player", nor
  `former-` and a number, the name a deleted account keeps) or a password that breaks the password rules is a
  configuration error, and the app doesn't start, like a missing `SECRET_KEY`. Every time the app starts, after
  the migrations, it makes sure this account exists: if no live player has that `name_key`, it creates one (admin,
  the cleaned `ADMIN_NAME` as its name, an orange ball with the happy face, no inviter); if one does, that player
  becomes an admin, whoever they were. Either way the account's password becomes `ADMIN_PASSWORD`: it is hashed
  again only when the stored hash doesn't match it (or is outdated), so a restart with the same password writes
  nothing; its unused reset links are deleted. Editing `.env` and restarting is how the password is changed or
  recovered. Since the server owns this account: its "Change password" is hidden on `/me` and `POST /me/password`
  answers 422; renaming it to another `name_key` is refused (422, on the name field: change `ADMIN_NAME` instead);
  deleting it (`POST /me/delete`) answers 422 and changes nothing; admins can't make a reset link for it (`POST
  /admin/resets`, nor `reset-link` on the command line), revoke its rights (`/admin` shows it as "set by the
  server" instead of a Revoke button) or merge it away as `remove` (merging another account into it as `keep` is
  allowed). Each refusal answers 422 with its reason. If `ADMIN_NAME` changes, the account of the old name stays
  an ordinary admin (revoke it on `/admin` if wanted) and the new name gets the account above. Without both
  variables nothing of this happens.
- Admin page (`/admin`; 404 for everyone else, on every route including POSTs): the disputed matches with their
  reasons (reinstate, void, edit), all matches (30 per page, `?page=`) with void and edit, the table poster (print,
  renew), the reset link form, the admins, and the merge form. Void, reinstate, renew and merge sit behind confirm
  dialogs. `GET/POST /admin/matches/{id}/edit` corrects format, scores and date (quick entry or per game; the
  date is only changed when the field differs); invalid input answers 422 and changes nothing. Every match action
  rebuilds the ratings. Admins see an "Admin" link in the top nav and on the settings page; nobody else does. The
  merge button checks the two selects first, so an empty choice shows the browser's message instead of opening
  the confirm dialog.
- Merge (`POST /admin/merge`, `keep` and `remove`): every match of `remove` (as reporter, opponent or status
  changer), every token it created (posters, invites, reset links) and every player it invited moves to `keep`
  (`keep` never ends up as its own inviter); `keep` becomes an admin if `remove` was one; `remove` is anonymised
  like a deleted account, so its post on the board and its "I'm in" responses are dropped rather than moved to
  `keep`, and the ledger is rebuilt. Refused when it is the same player, when either is deleted, or when the two
  have played each other (their matches would become matches against oneself). Whether an admin decided a match is
  stored on the match (`admin_decided`), so a merge can't turn an admin's decision into a player's own dispute or
  withdrawal. A merge redirects (303) to `/admin?merged=<keep id>` ("Merged into <keep>"); a refusal answers 422
  with the form.
- Every unsafe request (POST and the like) must carry an `Origin` (or, without one, a `Referer`) matching the
  origin of `BASE_URL` (and `http://testserver` with `DEBUG`), compared without regard to case; otherwise it gets
  403, the styled "Foul serve" page (plain text for htmx requests and when the page can't be rendered). Signed-out visits to a page that needs a sign-in are redirected (303) to `/auth/login?next=…`; an htmx
  request there instead gets 401 with `HX-Redirect` to that URL, whose `next` is the page the browser shows
  (`HX-Current-URL`). Admin pages answer 404 to everyone else.

## Matches

- Singles only. A match is entered by one of the two players (the reporter) against an opponent.
- Formats: best of 1, 3 or 5. Scores are entered per game (detailed), or as games won only (quick).
- A valid game: when the loser has 9 points or fewer, the winner has exactly 11; otherwise the winner has exactly
  the loser's points plus 2 (12–10, 14–12). Points are 0–99.
- A valid match: the winner has exactly `(format + 1) / 2` games, and no game is played after the match was decided.
- `played_at` defaults to now. It can be set up to 7 days back and never in the future. It is stored in UTC and
  shown in `TIMEZONE` (Europe/Berlin).
- A match counts as soon as it is saved. The opponent sees a badge for it (below) and can dispute it for 48 hours
  after it was saved. The reporter can withdraw it in the same 48 hours.
- Status: `active` (counts), `disputed` (doesn't count until an admin decides), `void` (withdrawn or rejected; kept
  for the record, never counts). Admins can set a disputed match back to active, void any match, or correct its
  scores and date.
- Nothing is emailed. Signed-in players see a badge in the header for the matches recorded against them that they
  can still dispute (`active`, not decided by an admin, saved less than 48 hours ago) and haven't opened yet. It
  shows how many there are and links to the oldest one, whose page has the dispute button. Opening a match page
  as its opponent marks that match seen (`opponent_seen_at`); nobody else's visit does. Admins see the number of
  disputed matches as a badge on the Admin link (top nav and settings page) and, on phones, where the top nav is
  hidden, as a header badge that links to `/admin`. Badges are counted on each page load; nothing polls.
- Who may do what: the opponent can dispute an `active` match; the reporter can withdraw an `active` or `disputed`
  one (it becomes `void`); both only in the 48 hours, and nobody else can do either. The dispute reason is 1–500
  characters. Admins set a `disputed` match back to `active`, void any match that isn't void yet, or correct the
  format, scores and date of any match; a correction has no 7-day limit but can't move a match into the future.
  A void match stays void. An admin's decision is final: once an admin has set a match's status or corrected it
  (stored as `admin_decided` on the match), neither player can dispute or withdraw it.
- Record form details: `GET /matches/new` (sign-in needed; `?opponent=<id>` preselects). Opponent chips show recent
  opponents first, then the best rated players; `GET /matches/opponents?q=` searches by name. Deleted accounts and
  yourself are never offered. Game rows beyond the format are hidden, and quick entry (games won only) is a toggle.
  `POST /matches/preview` (htmx) answers with both rating callouts and "Match decided: you win 3-1", a hint while
  the entry is incomplete, or the validation message. `POST /matches` saves and redirects with 303 to
  `/matches/{id}?new=1`; on an error the form is shown again with the values and the message (422). Without JavaScript the form still posts as a plain form.
- Match page: public. `?new=1` plays the ball burst once (not under reduced motion). Withdraw and dispute (a reason
  is required) sit behind confirm dialogs and are shown only to the person who may use them, only inside the
  window. The dispute reason is shown to the two players and to admins only. `/matches` lists all matches of every status, newest first by `played_at`, 30 per page (`?page=`).
- The record form's live preview uses the players' current ratings and counters. A back-dated match can end up
  with different numbers after the replay.

## Up for a game?

A board where signed-in players say they want to play today and others say they're in. Nothing is emailed or
pushed: it shows on Home, on `/play` and as a header badge.

- **Signed in only.** Posts are shown to signed-in players only: Home has the board strip only when signed in, and
  `/play` and every board POST need a sign-in (signed out, `GET /play` redirects to `/auth/login?next=/play`).
- **One open post per player.** It says "Now", or "Later today" with a start time (required) and an end time
  (optional), both local times in `TIMEZONE` on today's date, plus an optional note of up to 140 characters
  (trimmed, runs of whitespace become one space, empty means none). The end must be after the start and not
  already over; a start in the past is fine. `POST /play` creates your post or changes it (its "I'm in" list
  stays); `POST /play/delete` takes it down, without a confirm dialog. A refused form answers 422 with the error on
  its field (start, end or note), like the other forms.
- **Expiry.** A post ends at its end time, or at the next local midnight when it has none ("Now" posts too), so on
  the days the clocks change a day is 23 or 25 hours long. An ended post is never shown or counted again, and it
  is deleted with its responses at the first page anyone opens after it ended, and before every board write.
  Nothing of it is kept.
- **I'm in.** Other signed-in players press "I'm in" on a post (`POST /play/{id}/in`) and can take it back
  (`POST /play/{id}/out`). Pressing twice is one response; taking back what isn't there changes nothing. Nobody
  can respond to their own post (the button isn't shown; a crafted POST answers 422). Responding to a post that
  has ended or was taken down changes nothing and shows "That game is off." on `/play`.
- **A post shows** the poster's avatar and name, when ("Now", "16:00–17:30", "From 16:00", and once a window has
  started "Now, until 17:30" or "Now"), the note, the poster's "how to reach me" line, and the avatars and names of
  those who are in, earliest first. It links to Record match with the other player preselected
  (`/matches/new?opponent=<id>`): someone else's post to its poster, your own post to each player who is in.
- **Order.** `/play` shows your own post first, then the others by when they start ("Now" posts by when they were
  posted), earliest first. Home's strip shows the first 3 of the same list and links to `/play`; with no posts it
  says nobody is up for a game yet and links to `/play` to post one.
- **Forms** post normally and answer 303 to `/play`, or to Home with `back=home` (no other value is accepted), at
  the post's anchor. Everything works without JavaScript.
- **Badge.** The poster sees a header badge with the number of "I'm in" responses on their open post that they
  haven't seen, linking to `/play`. Opening `/play` marks them seen (`seen_at`); Home doesn't. A response taken
  back and given again counts as new. Like the other badges it is counted on each page load; nothing polls.
- **Navigation.** From 900 px the top nav has "Play" after "Home" for signed-in players. The phone tab bar keeps
  its five places, so on phones `/play` is reached from Home's strip and from the badge.
- **Deleted and merged players:** see Players and sign-in; their post and responses go with them.
- **Data:** `game_posts` (`player_id` unique, so one post per player; `starts_at`, NULL for "Now"; `ends_at`;
  `note`; `created_at`, `updated_at`) and `game_responses` (`post_id` and `player_id`, unique together;
  `created_at`; `seen_at`). Times are naive UTC like everywhere else. Responses are deleted with their post, and
  both with their player (`ON DELETE CASCADE`). Migration `0003` adds them and `players.contact`.

## Ratings

Ratings are never edited directly. After every change to matches, the whole history of `active` matches is replayed
in `played_at` order (ties broken by id), and every derived value is written again: rating changes, player ratings
and counters, and awards.

- Everyone starts at 1000.
- Expected score of A against B: `E_A = 1 / (1 + 10 ** ((R_B - R_A) / 400))`.
- K is per player: 40 for a player's first 10 matches (matches played before this one < 10), 24 after that.
- Margin multiplier from games: `M = 1 + 0.15 * (games_winner - games_loser - 1)`. Best of 1 gives 1.0; a 3–0
  gives 1.3.
- Change for each player: `Δ = K * M * (S - E)`, where S is 1 for a win and 0 for a loss. Because each player has
  their own K, the two changes don't have to cancel out.
- Ratings are stored as floats and shown rounded to whole numbers.
- A player with fewer than 5 counted matches is **provisional**. They are listed under the ranked players, as
  "Visiting researchers", and have no rank number.

### Tiers

| Tier | From rating |
|---|---|
| Bachelor Student | below 850 |
| Master Student | 850 |
| PhD Student | 950 (everyone starts here) |
| Postdoc | 1050 |
| Junior Professor | 1150 |
| Professor | 1250 |
| Nobel Laureate | 1400 |

A rating exactly on a floor belongs to that tier. The progress bar to the next tier fills from the tier's floor to
the next floor. Bachelor Student has no floor, so its bar is measured over the 100 points below Master Student
(750 to 850) and stays empty below that; Nobel Laureate has no next tier, so its bar is full.

## Semesters

Heidelberg's official semesters. The summer semester runs from `SEMESTER_SUMMER_START` (`04-01`), and the winter
semester runs from `SEMESTER_WINTER_START` (`10-01`) to the day before the next summer start. Boundaries are local
dates in `TIMEZONE`. Labels: `SoSe 27`, `WiSe 26/27`; the key is `2027S` or `2026W`.

Ratings carry on across semesters. Semesters are only a view:

- **This semester leaderboard:** players with at least one counted match in the semester, ordered by the sum of
  their rating changes in it (ties broken by the rating at the end), with matches and W–L.
- **Archive:** for each past semester, the final table: everyone's rating after their last match before the
  semester ended, ranked, plus that semester's gain leaderboard. It is computed from the rating changes, not
  stored, so it stays correct after a rebuild.
- The counters on Home ("This semester so far") count the current semester.

## Awards

Each player can earn each award once. The awards are checked for both players after every match in the replay, and
`earned_at` is that match's `played_at`. Awards that need per-game scores ignore quick-entry matches. Local times
are in `TIMEZONE`.

| Code | Symbol | Name | Rarity | Earned when |
|---|---|---|---|---|
| `first_contact` | α | First Contact | paper | plays their first match |
| `critical_mass` | κ | Critical Mass | paper | has played 25 matches |
| `avogadro` | Nₐ | Avogadro | gold | has played 100 matches |
| `five_sigma` | 5σ | Five Sigma | blue | wins 5 matches in a row |
| `perpetual_motion` | ∞ | Perpetual Motion | gold | wins 10 matches in a row |
| `gravitational_collapse` | ↓ | Gravitational Collapse | paper | loses 5 matches in a row |
| `quantum_tunneling` | ℏ | Quantum Tunneling | blue | beats an opponent rated at least 150 higher before the match |
| `perfect_vacuum` | ∅ | Perfect Vacuum | gold | wins a game 11–0 |
| `superposition` | ψ | Superposition | paper | wins a game with 13 or more points |
| `phase_transition` | T꜀ | Phase Transition | blue | wins a best-of-3 or best-of-5 after losing the first game |
| `maximum_entropy` | S | Maximum Entropy | blue | has played 8 different opponents |
| `entanglement` | ⊗ | Entanglement | blue | has played the same opponent 10 times |
| `noether` | ∂ | Noether's Theorem | gold | has an exactly even record of at least 5–5 against one opponent |
| `uncertainty` | Δx | Uncertainty Principle | blue | their last 6 results alternate win and loss |
| `brownian_motion` | ξ | Brownian Motion | blue | plays 5 matches on one local day |
| `dark_matter` | ☾ | Dark Matter | paper | plays a match at 20:00 or later, local time |
| `cosmic_dawn` | ☼ | Cosmic Dawn | paper | plays a match before 09:00, local time |
| `escape_velocity` | vₑ | Escape Velocity | blue | reaches a rating of 1150 |

## Pages

All pages are server-rendered and work without JavaScript; htmx and small scripts improve them. Home, Leaderboard,
player profiles, Stats, Awards, Archive, About and Privacy are public and read-only, except for what only signed-in
players see: the board strip on Home and the "how to reach me" line on profiles. Recording, disputing, the board
(`/play`) and settings need a sign-in; admin pages need an admin. The footer of every page says, in one short line,
that the app is run by players and not by the institute.

| Page | Path | Contents |
|---|---|---|
| Home | `/` | parrot hero with pause; your rank card (signed in); Up for a game? strip (signed in: the first 3 open posts, a link to `/play`); This semester counters; podium top 3 + 4–6; latest matches; recently unlocked awards |
| Leaderboard | `/leaderboard?view=all\|semester` | rank, avatar, name, tier, form sparkline (last 10 rating points), rating, 7-day change, W–L, streak; visiting researchers; tier ladder. Refreshes itself every 30 s |
| Up for a game? | `/play` | sign-in needed: your post's form (now or a time window today, a note; change or take it down), every open post with I'm in or take it back, who's in, how to reach the poster, Record match links |
| Record match | `/matches/new` | opponent search with avatar chips, format, games (steppers) or quick entry, live rating-change preview, date, save |
| Match | `/matches/{id}` | result, games, rating changes (with a ball burst right after saving), withdraw or dispute while allowed |
| Matches | `/matches` | all matches, newest first, paginated by 30 |
| Profile | `/players/{id}` | avatar, tier, rating chart, W–L, streaks, nemesis and favourite opponent, head-to-head table, award shelf, recent matches; how to reach them (signed-in viewers only) |
| Settings | `/me` | name, colour, face, change password, invite a colleague (QR code), how to reach me, sign out, delete account; for the admin from the environment the name is read-only and change password and delete account are notes |
| Stats | `/stats` | matches per week (16 weeks), activity heatmap by weekday and hour, biggest upsets, longest games, top rivalries |
| Awards | `/awards` | every award with its holders, rarest first; locked ones greyed |
| Archive | `/semesters`, `/semesters/{key}` | past semesters and their final tables |
| About | `/about` | how the Elo maths works, tiers, awards |
| Privacy | `/privacy` | what is stored (name, avatar, password hash, who invited whom, admin flag, matches, sign-in times, hashed invite and reset links, the optional how-to-reach-me line and who sees it, board posts and "I'm in" responses: hidden once the post ends, at the latest at the end of its day, and deleted at the next page anyone opens) and why; no email; the cookie; that the app is run independently by players, not by the institute, which processes none of the data; the operator, responsible for the data, from `PRIVACY_CONTACT` |
| Sign in | `/auth/login`, `/join`, `/auth/welcome`, `/auth/reset` | name and password form; join link from a QR code; onboarding; new password from a reset link |
| Admin | `/admin`, `/admin/poster` | disputed matches, all matches with void/correct, table poster (print, renew), reset links, admins, merge two players; the printable poster. The admin from the environment is missing from the reset select and the merge's `remove` select, and is listed as "set by the server" among the admins |

Errors: 403 ("Foul serve") and 404 ("Ball out of bounds", a ball rolling off the table edge) are styled pages for
browsers; so is 500 ("Net cord"), which never shows a traceback unless `DEBUG` is on. htmx requests, `/static`
and every other status keep the default answers, and `/healthz` stays JSON. A cross-site POST stopped by the
Origin check gets the same 403 page, in plain text for htmx requests or when templates aren't available. `/static/manifest.webmanifest` (name "ITP Open", standalone, paper
colours, relative URLs so it works under `ROOT_PATH`) is linked from every page, with the icons from
`scripts/make_icons.py`.

Home and Leaderboard details:

- Home shows the rank card and, below it, the Up for a game? strip only when signed in. A signed-in player who is
  still provisional sees "Visiting researcher" and how many matches are missing instead of a rank. The "7 days"
  change is the sum of the rating changes of matches played in the last 7 days (0 without any). Counters are for the
  current semester and count active matches only: matches (and how many in the last 7 days), players with a counted
  match, points (detailed matches only, with the longest game), and awards unlocked (of 18 kinds). Latest matches
  and recent awards are the 4 and 3 newest counted ones; a match gets an "upset" tag by the rule below.
- `/leaderboard?view=all` ranks players with at least 5 counted matches by rating; the others are listed as
  "Visiting researchers" without rank, most matches first. `view=semester` ranks every player with a counted match
  in the current semester by the rating gained in it (ties by rating); the 7-day column becomes the semester gain
  and W-L the semester's record. Visiting researchers there are players with fewer than 5 matches overall who
  haven't played in the semester. Deleted players never appear. An unknown `view` means `all`.
- An htmx request to `/leaderboard` gets only the board (segmented control, table, visiting researchers); the
  board polls itself every 30 s with `refresh=1`, which keeps the rows from sliding in again.

Stats, Awards, Archive and About details:

- Stats counts active matches only, in `TIMEZONE`. Matches per week: the last 16 weeks, Monday to Sunday, the last
  one being this week. The heatmap is 7 weekdays (Monday first) by 24 local hours, so a match at 19:30 UTC in
  winter lands in the 20:00 cell. Biggest upsets: the 5 wins with the largest rating gap, using the ratings
  before the match, and only when the gap is at least 100 (so there can be fewer than 5). Longest games: the 5
  games with the most points in detailed matches. Top rivalries: the 5 pairs with the most matches against each
  other, at least 2; ties go to the closer record, then the lower ids.
- Awards lists all 18 awards, rarest first: gold, then blue, then paper; within a rarity, fewer holders first, then
  catalogue order. Holders are listed earliest first, with deleted players left out; an award nobody holds is
  shown greyed with "Nobody yet".
- Archive (`/semesters`) lists every semester before the current one, newest first, from the semester of the first
  counted match, with its match and player counts. `/semesters/{key}` (404 for an unknown, current or future key,
  or one outside that list) shows the final table of everyone with a counted match before the semester ended,
  ranked by the rating after their last such match, and the gain leaderboard of those who played in it. Deleted
  players are left out.
- About takes K, the margin step and the provisional limit from the code, so it can't disagree with Ratings.

Nemesis: the opponent with the most wins against the player (at least 3 matches played together). Favourite
opponent: most matches played together. Upset: a win over an opponent rated at least 100 higher before the match.

## Configuration

Environment variables, read by `app/config.py`:

| Name | Default | Meaning |
|---|---|---|
| `BASE_URL` | `http://localhost:8000` | full public URL including any sub-path, e.g. `https://example.de/pingpong`; used for the links in QR codes and reset links and for the Origin check |
| `ROOT_PATH` | empty | the sub-path the proxy strips, e.g. `/pingpong`; the container's entrypoint passes it to uvicorn through `--root-path`, and links are built from the request's `root_path` (the app itself doesn't read it) |
| `SECRET_KEY` | none; required unless `DEBUG` | signs session cookies |
| `DATABASE_URL` | `sqlite:///./data/itp-open.db` | `sqlite:////data/itp-open.db` in the container |
| `DEBUG` | `false` | dev mode: a fixed secret key, the style-guide page |
| `TIMEZONE` | `Europe/Berlin` | |
| `SEMESTER_SUMMER_START`, `SEMESTER_WINTER_START` | `04-01`, `10-01` | `MM-DD` |
| `SESSION_DAYS` | `365` | how long a sign-in lasts; every visit renews it |
| `PRIVACY_CONTACT` | `the players who run this site` | the operator of this instance (a name and how to reach them), shown on the privacy page as responsible for the data |
| `ADMIN_NAME` | none | the global admin's player name (2–24 characters, not "Former player", nor `former-` and a number, the name a deleted account keeps), compared like `name_key`; set together with `ADMIN_PASSWORD` or not at all. See Players and sign-in, Admin from the environment |
| `ADMIN_PASSWORD` | none | that admin's password (8–256 characters), set again on every start; use a strong one |

The container also reads `FORWARDED_ALLOW_IPS` (default `*`; the proxies uvicorn trusts for `X-Forwarded-*`) in its
entrypoint, not in `app/config.py`. `.env.example` lists every setting with comments. Settings that no longer
exist (`ADMIN_EMAILS`, `ALLOWED_EMAIL_DOMAINS`, `SMTP_*`, `MAIL_FROM`) are ignored if they are still set.

## Command line

`python -m app.cli <command>` (also `python -m app`) uses the same environment variables.

- `seed [--reset] [--players 14] [--matches 300] [--seed 7] [--force]`: fills the database with demo players and
  matches over the last 120 days (30 % quick entries, 2 disputed, 1 void). It needs `DEBUG` or `--force`.
  `--reset` drops and recreates all tables; without it, seeding a database that already has players is refused.
  It also gives 3 players a "how to reach me" line and puts 2 "Now" posts for today on the board, one with an
  "I'm in".
  The same options give the same players and scores; dates are counted back from today. Seeded players have no
  password and nobody is an admin; sign in as one with `reset-link`.
- `rebuild`: replays all matches, rewrites ratings and awards, and prints how many matches it replayed.
- `poster-link [--renew]`: prints the table poster's join link, creating the poster if there is none; `--renew`
  replaces it, so the old poster stops working. This is how the first player registers.
- `make-admin <name>`: makes the player with that name (compared like at sign-in) an admin. The alternative to
  `ADMIN_NAME` and `ADMIN_PASSWORD` for the first admin.
- `reset-link <name> [--days 7]`: prints a password reset link for the player. For the admin from the
  environment it exits with 1 and says to change `ADMIN_PASSWORD` and restart.
- All three need the tables to exist; `make-admin` and `reset-link` exit with 1 for an unknown or deleted name.
- `backup DEST`: copies the SQLite database to `DEST` with SQLite's online backup API, so it is a valid database
  even while the app is writing, and prints the size. It refuses an existing `DEST` and non-SQLite URLs, and creates
  missing parent folders.

## Container image

`Dockerfile` builds in two stages (`uv sync --locked --no-dev --no-install-project`, then `python:3.14-slim-bookworm`
with the venv, `app/`, `migrations/` and `alembic.ini`). The project itself is not installed into the venv: the
image installs only the locked dependencies and runs the app from `/app` (the working directory, so on the import
path). It runs as uid 10001 with `DATABASE_URL=sqlite:////data/itp-open.db`, a `/data` volume, port 8000 and a
`/healthz` health check. `docker/entrypoint.sh` stops with a message if `/data` isn't
writable, runs `alembic upgrade head`, and starts uvicorn with `--proxy-headers`, `--forwarded-allow-ips` and
`--root-path`; given a command instead (`docker compose run --rm itp-open python -m app.cli make-admin …`), it runs
that after migrating. The admin from the environment is ensured by the app's own startup, so it happens after
`alembic upgrade head` in the container and with `uvicorn … --factory` in development alike; when the `players`
table doesn't exist yet (an unmigrated, unseeded database) the app logs a warning and starts without it. `docker-compose.example.yml` shows one service, `itp-open`, with the image
`ghcr.io/<owner>/itp-open:latest`, a named volume `itp-open-data` and `127.0.0.1:8000:8000` for the user's proxy;
backups run with `docker compose exec itp-open python -m app.cli backup /data/backups/x.db`.

`.github/workflows/ci.yml` runs ruff and pytest on every push and pull request. `release.yml` runs them again on tags
`v*.*.*`, then builds `linux/amd64` and `linux/arm64` and pushes to `ghcr.io/<owner>/itp-open` (the name set in the
workflow, not taken from the repository's) tagged `X.Y.Z`, `X.Y` and
`latest` (the last two only for a release, not a pre-release). A tag that isn't `vX.Y.Z` fails before building.

`README.md` is the operator's guide: local development, configuration, deployment behind a proxy, forgotten passwords,
the nightly backup, releasing, and the known gaps (what has never run on a phone or on GitHub).
