from markupsafe import Markup

from app.services import qr


def test_qr_svg_has_viewbox_title_and_no_size():
    svg = qr.qr_svg("http://testserver/join?t=abc", "Join")
    assert isinstance(svg, Markup)
    assert svg.startswith("<svg viewBox=")
    assert "<title>Join</title>" in svg
    assert " width=" not in svg.split(">", 1)[0]
    assert "#1b2433" in svg


def test_qr_svg_escapes_the_title():
    assert "<title>A &amp; B</title>" in qr.qr_svg("x", "A & B")
