# ITP Open — design system

The look is **industrial sketching**: flat colour, crisp ink outlines, halftone-dot shading and dotted offset
shadows, on warm paper. Mobile first; the desktop layout is the same content with more room. The mockups in
`mockups/` are the reference. Copy their markup and numbers, not their templating (below).

## Rules

- No decorative props: no tape, stamps, label strips, tilted cards, torn edges or handwritten notes. Halftone is
  shading or shadow on a real element, never wallpaper.
- No spin arrows or spin lines on balls.
- Dimension lines and dot-line-arrow callouts only where they carry real information (Ø 40 mm, 2 740 mm,
  "Δ 6 pts to promotion", rating 1244 ●─▶ 1262).
- Every animation has a `prefers-reduced-motion` alternative. The parrot GIFs have a pause button that swaps in
  the still PNGs; under reduced motion the stills are shown from the start.
- Touch targets are at least 44 px. Text contrast meets WCAG AA.

## Tokens

| Token | Value | Use |
|---|---|---|
| `--paper` | `#f4efe6` + `/static/img/paper-grain.png` | page background (kept after comparing alternatives) |
| `--card` | `#fffdf8` | cards, panels, tab bar |
| `--ink` | `#1b2433` | text, outlines (2 px; 2.5–3.5 px on big balls), halftone dots |
| `--ball` | `#ff7a1a` | primary action, highlights, the hero ball |
| `--table` | `#1f5aa6` | links, the table, charts |
| `--win` | `#17694a` | positive rating change text |
| `--loss` | `#a8321f` | negative rating change text |
| `--accent` | `#b0480a` | "upset" tag, "you" marker |
| `--muted` | `#3d4757`, `#4a5466` | secondary text |

Avatar ball fills: orange `#ff8a3d`, cream `#fff4df`, mint `#86dcb6`, sky `#93c5ff`, lilac `#c9b0ff`, rose
`#ff9db4`, lemon `#ffd95a`, ink `#3a4a66` (light features). Faces: happy, grin, wink, cool, focused, sleepy,
surprised, smug.

Award rarity: paper = card fill, blue = table blue with card-coloured symbol, gold = `#e8b23a`.

## Type

Self-hosted (`app/static/css/fonts.css`), never from a CDN:

- **Fraunces**: headings (650–700, `font-variation-settings: 'SOFT' 100`, `'opsz' 144` on big sizes), the `pen` of the
  wordmark, award symbols.
- **Instrument Sans**: body text and UI.
- **JetBrains Mono**: ratings, scores, dates, dimension labels.

## Wordmark

The header shows "ITP Open" as a wordmark (`wordmark()` in `macros/ui.html`, styles `.wm*` in `app.css`), from
`wordmark/header-wordmark.html`. It is one image to assistive technology: `role="img" aria-label="ITP Open"`, every
`<img>` with `alt=""`, and the `pen` text hidden. It is static, so reduced motion needs no variant.

- **Pieces** (sizes in em of `.wm`, 21 px, 24 px from 900 px; colour `#702729`): the official ITP logo
  (`img/itp-logo.svg`, 2.8 em wide, .872 em above the baseline), a streak over it (`img/wordmark-streak.svg`,
  3.3264 em wide, raised .1455 em), the orange ball as the O (`img/wordmark-ball.svg`, a .7 em ball whose widened
  viewBox makes the image 1.15 em, offset -.15 em top and left, so the blurred shadow isn't clipped; negative
  margins keep the layout box at .7 em), and `pen` in Fraunces 500, `SOFT` 0, `WONK` 0, `opsz` 144, sloped 33
  degrees with a pale drop shadow.
- **The weave**: the streak runs in front of the I, behind the T, in front of the P's stem, through the hole and
  behind the bowl, and ends in a maroon contact mark. In-front segments carry a paper (`#f4efe6`) outline; behind
  segments are left out of the file.
- The logo file is official and never edited, resized by anything but CSS, or recoloured. The app icon stays the
  ball buddy.

## Patterns

From the mockups' shared CSS:

```css
.ht   { background-image: radial-gradient(var(--ink) 1.1px, transparent 1.5px); background-size: 6px 6px }
.ds   { position: relative; isolation: isolate; display: block }      /* dotted offset shadow */
.ds::after { content: ""; position: absolute; inset: 0; translate: 6px 6px; z-index: -1;
             border-radius: inherit; background-image: radial-gradient(var(--ink) 1.1px, transparent 1.5px);
             background-size: 6px 6px }
.shade { position: absolute; inset: 0; border-radius: inherit; pointer-events: none;   /* halftone crescent */
         background-image: radial-gradient(var(--ink) 1.1px, transparent 1.5px); background-size: 5px 5px;
         mask-image: radial-gradient(circle at 34% 30%, transparent 58%, #000 59%) }
```

`.ds` goes on a wrapper with no background, and the card with its fill sits inside it. Ball and table shading in SVG
uses a dot `<pattern>`. To avoid duplicate ids, the pattern and the avatar clip path are defined once per page, in a
hidden sprite in `base.html` (zero-sized, not `display: none`, so patterns and clip paths keep working).

**Badge.** A small count for something that needs the player: a ball-orange pill (`--ball`, 2 px ink outline, mono
numerals, `.badge`) in the header before the avatar, inside a link that is the 44 px tap target (`.badge-link`).
The round one counts the unseen matches against you and links to the oldest; admins on phones also get a square
one (`.badge-admin`, paper fill, so the two differ by shape and not only by place) that counts open disputes and
links to `/admin`. Where the top nav shows (900 px and up) and on the settings page, the disputes are a `.count` pill
next to "Admin" instead. The board's badge (`.badge-board`) counts new "I'm in" responses on your post and links
to `/play`, at every width: round like the matches ball but table blue with paper numerals, so it differs from
the orange ball by fill and from the admin square by shape. Nothing is shown at zero. The link carries the meaning in its `aria-label`; the count
itself is decoration.

## Reading the mockups

The mockups are design-canvas files. Their templating maps to Jinja as follows:

| Mockup | Jinja |
|---|---|
| `{{name}}` | `{{ name }}` |
| `<sc-for list="{{xs}}" as="x">` | `{% for x in xs %}` |
| `<sc-if value="{{c}}">` | `{% if c %}` |
| `<dc-import name="Avatar" color=… face=… size=…>` | `{{ avatar(player, size) }}` from `macros/avatar.html` |
| the `<helmet>` block | the stylesheet `app/static/css/app.css` |
| the `class Component … renderVals()` script | sample data only; the real data comes from the route |

| File | Screen |
|---|---|
| `MobileHome.dc.html` | Home, phone (the primary design) |
| `MobileRecord.dc.html` | Record a match, phone |
| `MobileLeaderboard.dc.html` | Leaderboard, phone |
| `Main.dc.html` | Home, desktop (top nav, podium, hero with dimension lines) |
| `Leaderboard.dc.html` | Leaderboard, desktop (table) |
| `Avatar.dc.html` | the ball-buddy avatar SVG |

Screens without a mockup (profile, stats, awards, archive, sign-in, settings, admin, errors) use the same tokens,
cards, `.ds` shadows, section headings and avatars. A new screen should look like it belongs between Home and
Leaderboard.

## Admin

Plain on purpose. `admin/index.html` stacks sections (`.section-h`): disputed matches and all matches as `.panel
.admin-list` rows (match line, `.tag` status, a `.row-wrap` of `.btn`s; the dispute reason sits in `.admin-reason`
with a red left edge) and the merge form. The table poster section has "Print poster" (a link to `admin/poster.html`) and "Renew…" (a
`dialog.confirm`); the reset-link section is a select of live players, and the link appears once in a `.link-box`
panel: a `.flash-success` line, a `.copy-row` (readonly mono input and a copy button, `data-copy` in `app.js`) and
the link's QR code (`.qr.qr-sm`). `admin/poster.html` is an `.poster` article (heading, a `.qr-poster` 14 cm wide,
three steps, the link in small mono type); `@media print` in `app.css` sets A4 with 15 mm margins and hides the
header, footer, tab bar and buttons, so it prints on one page. A5 adds the admin list. Void, reinstate and merge confirm in
`dialog.confirm`, with `<noscript>` forms as fallback. `admin/match_edit.html` reuses the record form's format,
games and date blocks without the preview and the steppers.

## Record match, match page and list

`matches/new.html` follows `MobileRecord` (numbered `.lbl` sections: opponent chips, format `.seg`, games card with
steppers, rating cards, date, save). Differences: the "Match decided" line sits under the games card, as part of the
swapped preview; the date is a labelled `datetime-local` field instead of "Played today, 17:42 / Change". Format and
quick-entry choices are radios and a checkbox, and CSS `:has()` hides the extra game rows and swaps the quick row in,
so they work without JS. The `+`/`-` buttons are `hidden` until `app.js` shows them (`button[data-step]`, which fires
`change` so htmx refreshes the preview). Opponent chips are radios inside `label.opp`; htmx swaps `#opponents` for
the search. No mockup exists for `matches/detail.html` and `matches/list.html`: the detail page is a `.ds` result card
(avatars, big score), a `.panel` game list, the same `.rec-cards` rating callouts (with count-up) and a withdraw/dispute
block whose `<dialog class="confirm">` forms are also given as `<noscript>` forms; the buttons that open the dialogs
are `hidden` until `app.js` shows them, so without JS only the `<noscript>` forms appear. The list reuses the Home match rows as
links with a status tag and a Newer/Older pager. The ball burst is `canvas[data-burst]` drawn by `app.js`: 24 orange
and white balls under gravity for about 1.2 s; it removes itself, is dropped under reduced motion, and `?new=1` is
removed from the address so a reload doesn't replay it.

## Profile and settings

No mockups. `players/profile.html` is a `.ds` header card (avatar with `view-transition-name: player-{id}`, name,
tier badge, rank, big rating; below 900 px the rating and the points to the next tier take a row of their own under
the avatar, so a long contact line or tier name doesn't squeeze the name), the rating chart in a `.panel` (`macros/charts.html`: faint tier bands with their
names, dashed floors, a halftone area, a self-drawing line, an orange end dot), `.stat` cards, `.award-card`s for
nemesis and favourite, the `.lb` table for head to head, a `.shelf` of award coins (locked ones dashed and
greyed) and the Home match rows. `players/settings.html` reuses the onboarding picker and the `<dialog class="confirm">`
pattern (with a `<noscript>` form) for deleting the account. Below the look form come "How to reach me"
(`#contact-h`: one text field with a hint and its own Save; the line shows on the profile head card as a muted
`.pf-contact`, to signed-in viewers only), "Change password" (current, new, repeat; `?saved=password` shows a `.flash-success`) and "Invite a colleague", whose button posts to
`players/invite.html`: a `.qr-invite` QR code 280 px wide, "Works once, until HH:MM", the link in a `.copy-row`,
"New code". `auth/reset.html` is the new-password card (twice) or a "This link doesn't work" card.

## Stats, awards, archive and About

No mockups. `stats.html` stacks `.panel.chart-panel`s and Home-style match rows: `bar_chart` (`macros/charts.html`,
16 weeks: ink-outlined table-blue bars, the count above each, a halftone over the latest bar) and `heatmap`
(7 by 24 ink dots whose radius grows linearly with the count; an empty hour is a faint speck; every dot has a
`<title>`), then three `.match-list` panels (upsets, longest games, rivalries). `awards.html` is a list of
`.award-card`s (two columns from 900 px) with the coin, rarity tag, holder avatars and a mono holder count; awards
nobody has earned drop the `.ds` shadow and become dashed with a greyed coin, like a locked profile award.
`semesters/index.html` is one `.match-list` panel of semesters; `semesters/detail.html` shows two `.lb` tables (final
table, biggest gains). `about.html` is prose (`.prose`, 44 em wide) with two `.formula` boxes, the tier ladder with
one sample avatar per tier (`.about-tiers`) and a `.shelf` of every award; its K, margin and provisional numbers
come from `app/domain/elo.py`.

## Components and templating

`app/static/css/app.css` holds the tokens and these components: `.card`, `.panel`, `.btn` / `.btn-primary`, `.chip`,
`.seg`, `.stepper`, `.tag`, `.section-h`, `.list-row`, `.counters`, `.tabbar`, `.topnav`, `.tier-ladder`, `.flash`
and `.field`. `/_styleguide` (only with `DEBUG`) shows them all on `base.html`.

- `.btn` is a single element: its `::before` is the dotted shadow and its `::after` the filled, outlined face, so
  no `.ds` wrapper is needed. It squishes on `:active`.
- Below 900 px the tab bar is shown and the top nav is hidden; from 900 px it is the other way round, inside a
  1180 px container.
- Every `@keyframes`, `animation` and `@view-transition` sits inside `prefers-reduced-motion: no-preference`.
- Templates build every link with `url_for(...)`, which returns a path starting with `ROOT_PATH`; a missing or
  misspelled route name raises, so the tests catch it.
- A child template can set `{% set active = 'home' %}` (or `leaderboard`, `stats`, `awards`, `record`) to mark the
  current nav item.
- The sprite in `base.html` holds the patterns `dots-5`, `dots-6`, `dots-7`, `dots-table` (blue, for sparklines) and
  `av-dots`, and the clip path `av-clip` (a circle of radius 46 in the avatar's 100x100 box). Avatars and
  sparklines refer to them and never define ids of their own.

## Macros and `app/static/js/app.js`

Import a macro file in the template that uses it (`{% from "macros/avatar.html" import avatar %}`); imports in
`base.html` aren't visible to child templates.

- `macros/avatar.html`: `avatar(color, face, size=36, delay="0s", label="")` is ported from `Avatar.dc.html` (same
  geometry; an unknown colour or face falls back to orange and happy). Without a `label` it is decorative
  (`aria-hidden`). `player_avatar(player, size)` uses the player's colour and face; a deleted player is cream and
  sleepy, labelled "Former player".
- `macros/ui.html`: `sparkline(values, w=56, h=26)` (polyline plus halftone area in a 112x34 box; no values draws
  nothing, one value or all-equal values a flat line), `coin(award, size=44)` (paper, blue or gold coin with the
  award's symbol in italic Fraunces at 0.42 of its size, a 2px outline and a halftone crescent, as in the award
  cards of `Main.dc.html` and `MobileHome.dc.html`; colours follow the rarity rule above), `tier_badge(tier)` (a `Tier` or a name), `delta(x)`, `callout(before, after)` (the new rating counts
  up from the old one) and `section_heading(text, link=None)` (`link` is `(label, href)`).
- The sparkline's draw-in uses `pathLength="1"` and a dash of 1, not the mockup's fixed 200, so it fits any length.
- `app.js` has no dependencies and everything works without it. `button[data-pause]` swaps every `img[data-still]`
  in its `[data-pause-scope]` (or the page) between the GIF (the img's `src`) and the still PNG (`data-still`); under
  reduced motion the stills show from the start. `data-label-pause` / `data-label-play` on the button set its text.
  `[data-countup="1262"]` (optional `data-from`, `data-duration`) counts up unless reduced motion is on.
  `.eye` elements without a delay get a random blink delay. `button[data-confirm="id"]` opens `<dialog id="id">`.
  After `htmx:afterSwap` the swapped fragment is initialised again.

## Sign-in pages

`templates/auth/` (login, welcome, join_invalid) use a centred `.auth` card (440 px, 560 px for onboarding) with
`.field` inputs and `.btn-primary`, no mockup. Sign-in asks for name and password (`autocomplete` `username` and
`current-password`) with one error line for a wrong pair and for too many tries; `join_invalid.html` is the 400
page of a dead join link. Onboarding asks for password and "Password again" (`new-password`) under the picker, with
the iPhone home-screen note below the form. It picks the colour and face with `.choice` radio rows (the input
is invisible and stretched over its avatar; `:has(input:checked)` draws the outlined, shadowed box). Colour
radios re-render the preview and face grid through `hx-get` on `/auth/faces`; face radios refresh only the preview
(`hx-select`), so focus stays on the grid. Without JavaScript the form still works; the preview then shows the
colour and face as last rendered.

## Errors, privacy and accessibility

`errors/404.html`, `403.html` and `500.html` extend `base.html` and share `.oob`: a code in mono, the headline, a lede
and buttons. The 404 scene is a blue table edge (`.oob-table`) and the surprised orange ball past it (`.oob-ball`); the
roll-off animation only runs under `prefers-reduced-motion: no-preference`, otherwise the ball sits in its landing pose.
`privacy.html` is `.prose` like About. The footer ends with one muted `p.footer-note` (13 px, `--muted`) under the nav,
"Run by players, not by the institute.", because the institute's logo in the header would otherwise suggest an institute
service. Icons: `scripts/make_icons.py` (Pillow, run once, output committed) draws the orange ball buddy at 192 and 512
px inside the maskable safe zone; `icon.svg` is the same drawing by hand; `manifest.webmanifest` uses relative URLs.

Focus: every `:focus-visible` ring is a 3 px ink outline on a 7 px ball-orange halo. `main` has `tabindex="-1"` as
the skip link's target, the three navs have distinct `aria-label`s (Main, Main mobile, Footer), `aria-current`
marks the active item, and in every form an error sits in the field it concerns: only that input gets
`aria-invalid="true"` and the error's id in its `aria-describedby` (after its hint's id, when it has a hint). An
error about no field (an avatar choice, too many tries, a used reset link) sits above the form's button and marks no
input. Sign-in's one answer for a wrong name or password concerns both, so it marks both. `button[data-validate]`
(with `data-confirm`) runs `reportValidity()` on the form's own fields before it opens a dialog.

## Home and leaderboard

`home.html` and `leaderboard.html` (with `partials/leaderboard_table.html`) follow `MobileHome` and `Main`, and
`MobileLeaderboard` and `Leaderboard`. One markup serves both widths: `.phone-only` and `.desk-only` (in `app.css`)
hide the parts that belong to the other width (the hero text, podium and two-line match rows are desktop; the
top-3 panel, stacked match rows and the list-style leaderboard are phone). The hero has the ball, table and
dimension lines (`.dims`, desktop only) as SVG layers with the parrots between them (the same percentages work at
every width); the pause button is `button[data-pause]` and its label and icon switch on `aria-pressed`, in CSS.
The leaderboard's segmented control is two links (`.seg`) that htmx turns into swaps of `#board` with a pushed
URL; each avatar sits in a span with `view-transition-name: player-{id}`. The tier ladder has the players'
avatars in each tier. Screens differ from the mockups in two places: "This month" became "This semester"
(Decision 17), and the rank card shows "Visiting researcher" while a player is provisional.

## Up for a game?

`board/play.html` and `macros/board.html` (`post_card`) are designed from the system, not from a mockup. A post is a
`.card.post` in a `.ds` wrapper: the poster's avatar (40) and name as a profile link, the window in mono
("Now", "16:00–17:30"), the note, "Reach me" with the contact line (plain escaped text, never a link), "In" with the
avatars (28) and names of those who are in, then the buttons: "I'm in" (primary) or "Not anymore", and "Record a
match". Your own post has a table-blue left edge and a "Your post" tag, and "Record with <name>" for each player who
is in. The posts form a grid (`.post-list`): one column on phones, cards of at least 340 px from 900 px; Home's
strip (`.post-strip`) is three columns from 900 px and shows the first 3 posts under the rank card with an "Open the
board" link. The form on `/play` (`.post-form`, 640 px wide, left-aligned like the page) has "Now" and "Later today" as
a two-part `.seg-radio`, two `input[type=time]` fields with their hint (hidden by `:has()` while "Now" is checked, no
JS), a note, "Post" or "Update" and, with a post, a separate "Take it down" button. Errors sit on their field like the
settings forms. The header badge `.badge-board` is the round badge with a table-blue fill and paper numerals, at every
width, before the admin square. At 900 px the nav gap narrows to 14 px (up to 1099 px) so "Play" and an admin's count
still fit beside three badges.
