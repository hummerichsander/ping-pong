"""QR codes as inline SVG, for the poster and invite links."""

import segno
from markupsafe import Markup


def qr_svg(data: str, title: str) -> Markup:
    """An inline SVG of `data` with a `viewBox` and no size (CSS sizes it) and a white quiet zone."""
    svg = segno.make(data, error="m").svg_inline(
        omitsize=True, dark="#1b2433", light="#ffffff", border=4, title=title
    )
    return Markup(svg)
