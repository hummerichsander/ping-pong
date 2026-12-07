# Spin Physics — design system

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

- **Fraunces**: headings (650–700, `font-variation-settings: 'SOFT' 100`, `'opsz' 144` on big sizes), the italic
  wordmark, award symbols.
- **Instrument Sans**: body text and UI.
- **JetBrains Mono**: ratings, scores, dates, dimension labels.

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

## Components and templating

`app/static/css/app.css` holds the tokens and these components: `.card`, `.panel`, `.btn` / `.btn-primary`, `.chip`,
`.seg`, `.stepper`, `.tag`, `.section-h`, `.list-row`, `.counters`, `.tabbar`, `.topnav`, `.tier-ladder`, `.flash`
and `.field`. `/_styleguide` (only with `DEBUG`) shows them all on `base.html`.

- `.btn` is a single element: its `::before` is the dotted shadow and its `::after` the filled, outlined face, so
  no `.ds` wrapper is needed. It squishes on `:active`.
- Below 900 px the tab bar is shown and the top nav is hidden; from 900 px it is the other way round, inside a
  1180 px container.
- Every `@keyframes`, `animation` and `@view-transition` sits inside `prefers-reduced-motion: no-preference`.
- Templates build links with `url_for(...)`, which returns a path starting with `ROOT_PATH`. `base.html` uses
  `nav_url(...)` for pages whose route may not exist yet; it gives `#` for an unknown route name. The names it
  uses are `home`, `leaderboard`, `stats`, `awards`, `record`, `profile` (`player_id`), `login`, `about`,
  `privacy` and `archive`.
- A child template can set `{% set active = 'home' %}` (or `leaderboard`, `stats`, `awards`, `record`) to mark the
  current nav item.
- Until F3 the logo and the profile spot hold a plain orange circle (`.avatar-dot`).
