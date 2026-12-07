"""The avatar and UI macros, rendered through the app's own Jinja environment."""

import re
from pathlib import Path

import pytest
from markupsafe import escape

from app.domain.awards import AWARDS
from tests.conftest import login
from tests.factories import make_player

FILLS = {
    "orange": "#ff8a3d",
    "cream": "#fff4df",
    "mint": "#86dcb6",
    "sky": "#93c5ff",
    "lilac": "#c9b0ff",
    "rose": "#ff9db4",
    "lemon": "#ffd95a",
    "ink": "#3a4a66",
}
FACES = ["happy", "grin", "wink", "cool", "focused", "sleepy", "surprised", "smug"]
MOCKUP = Path(__file__).parents[2] / "docs" / "design" / "mockups" / "Avatar.dc.html"


@pytest.fixture
def render(app):
    """Render a template snippet with the macros imported."""
    env = app.state.templates.env
    header = (
        '{% from "macros/avatar.html" import avatar, player_avatar %}'
        '{% from "macros/ui.html" import sparkline, coin, tier_badge, delta, callout, section_heading %}'
    )

    def _render(source: str, **context) -> str:
        return env.from_string(header + source).render(**context)

    return _render


def test_all_avatars_render(render):
    for color, fill in FILLS.items():
        for face in FACES:
            svg = render(f"{{{{ avatar('{color}', '{face}', 48) }}}}")
            assert 'viewBox="0 0 100 100" width="48" height="48"' in svg
            assert f'fill="{fill}"' in svg
            assert f'data-face="{face}"' in svg


def test_avatar_has_no_ids(render):
    """Avatars point at the sprite in base.html only, so a hidden first avatar can't break the rest."""
    svg = render("{{ avatar('mint', 'wink', 36) }}{{ avatar('sky', 'cool', 36) }}")
    assert " id=" not in svg
    assert "url(#av-dots)" in svg and "url(#av-clip)" in svg


def test_avatar_matches_mockup_geometry(render):
    """Every fixed shape attribute in Avatar.dc.html appears in the macro output at 30, 48 and 96 px."""
    mockup = re.sub(r"<defs>.*?</defs>", "", MOCKUP.read_text(), flags=re.S)  # the sprite holds those
    shapes = re.findall(r"<(?:path|ellipse|circle|text)\b[^>]*>", mockup)
    assert len(shapes) >= 20
    for size in (30, 48, 96):
        svgs = "".join(render(f"{{{{ avatar('orange', '{face}', {size}) }}}}") for face in FACES)
        assert f'viewBox="0 0 100 100" width="{size}" height="{size}"' in svgs
        for shape in shapes:
            for key, value in re.findall(r'([\w-]+)="([^"]*)"', shape):
                if "{{" not in value:
                    assert f'{key}="{value}"' in svgs, (shape, key)


def test_avatar_unknown_values_fall_back(render):
    svg = render("{{ avatar('plaid', 'dazed', 36) }}")
    assert 'data-color="orange"' in svg and 'data-face="happy"' in svg


def test_avatar_label(render):
    assert 'aria-hidden="true"' in render("{{ avatar('mint', 'wink') }}")
    labelled = render("{{ avatar('mint', 'wink', 36, label='Ada L.') }}")
    assert 'role="img" aria-label="Ada L."' in labelled


def test_player_avatar(render, db):
    player = make_player(db, "Ada L.", color="rose", face="grin")
    svg = render("{{ player_avatar(p, 40) }}", p=player)
    assert f'fill="{FILLS["rose"]}"' in svg and 'data-face="grin"' in svg and 'width="40"' in svg


def test_deleted_player_avatar(render, db):
    from app.timeutil import utcnow

    player = make_player(db, "Former player", color="rose", face="grin")
    player.deleted_at = utcnow()
    svg = render("{{ player_avatar(p, 40) }}", p=player)
    assert f'fill="{FILLS["cream"]}"' in svg
    assert 'data-face="sleepy"' in svg and 'data-color="cream"' in svg
    assert 'aria-label="Former player"' in svg
    assert FILLS["rose"] not in svg


def test_sparkline(render):
    svg = render("{{ sparkline([1000, 1010, 1005], 56, 26) }}")
    assert 'width="56" height="26"' in svg
    assert svg.count("<polyline") == 1 and "<polygon" in svg
    points = re.search(r'<polyline[^>]* points="([^"]+)"', svg).group(1).split()
    assert len(points) == 3
    assert points[0].startswith("4.0,") and points[-1].startswith("108.0,")
    assert "url(#dots-table)" in svg and " id=" not in svg


@pytest.mark.parametrize("values", [[], [1000], [1000, 1000, 1000], [1000.0, 1000.4]])
def test_sparkline_degenerate(render, values):
    svg = render("{{ sparkline(v) }}", v=values)
    assert svg.startswith("<svg") and svg.rstrip().endswith("</svg>")
    assert "nan" not in svg.lower() and "inf" not in svg.lower()
    if values:
        ys = [
            float(p.split(",")[1])
            for p in re.search(r'<polyline[^>]* points="([^"]+)"', svg).group(1).split()
        ]
        assert all(0 <= y <= 34 for y in ys)
        if len(set(values)) == 1:
            assert len(set(ys)) == 1
    else:
        assert "<polyline" not in svg


def test_coin_rarities(render):
    by_rarity = {a.rarity: a for a in AWARDS}
    assert set(by_rarity) == {"paper", "blue", "gold"}
    for rarity, award in by_rarity.items():
        html = render("{{ coin(a, 56) }}", a=award)
        assert f"coin-{rarity}" in html
        assert f'aria-label="{escape(award.name)}"' in html and award.symbol in html
        assert "width:56px;height:56px" in html


@pytest.mark.parametrize("code", ["first_contact", "five_sigma", "avogadro"])
def test_coin_symbol_size_matches_mockup(render, code):
    # Main.dc.html: a 52 px coin has a 22 px symbol, whether it is one character (ψ) or two (5σ).
    award = next(a for a in AWARDS if a.code == code)
    html = render("{{ coin(a, 52) }}", a=award)
    assert "font-size:21.8px" in html


def test_tier_badge_delta_callout(render, app):
    tier = app.state.templates.env.globals["tiers"][1]
    assert ">Master Student<" in render("{{ tier_badge(t) }}", t=tier)
    assert ">Postdoc<" in render("{{ tier_badge('Postdoc') }}")
    up, down, level, none = (render("{{ delta(x) }}", x=x) for x in (17.6, -17.6, 0.2, None))
    assert "win" in up and ">+18<" in up
    assert "loss" in down and ">−18<" in down
    assert "muted" in level and ">0<" in level
    assert "muted" in none and ">–<" in none
    callout = render("{{ callout(1243.6, 1262.2) }}")
    assert ">1244<" in callout and 'data-countup="1262"' in callout and 'data-from="1244"' in callout


def test_section_heading(render):
    plain = render("{{ section_heading('Tiers') }}")
    assert plain == '<h2 class="section-h">Tiers</h2>'
    linked = render("{{ section_heading('Latest matches', ('All', '/matches')) }}")
    assert 'href="/matches">All</a>' in linked and "section-head" in linked


def header_of(html):
    return html[html.index("<header") : html.index("</header>")]


def test_header_shows_wordmark_and_user_avatar(client, db):
    signed_out = client.get("/_styleguide").text
    header = header_of(signed_out)
    assert 'class="wm"' in header and 'class="avatar"' not in header and "avatar-dot" not in signed_out
    login(client, "ada@uni-heidelberg.de", "Ada")
    signed_in = client.get("/_styleguide").text
    assert 'class="avatar"' in header_of(signed_in) and "avatar-dot" not in signed_in


def test_styleguide_shows_the_pieces(client):
    html = client.get("/_styleguide").text
    assert len(re.findall(r'data-color="\w+" data-face="\w+"', html)) >= 64
    for needle in (
        "spark-svg",
        "coin-paper",
        "coin-blue",
        "coin-gold",
        "tier-badge",
        "callout",
        "data-countup",
    ):
        assert needle in html, needle
    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids))
