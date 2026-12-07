"""Static and developer pages."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get("/_styleguide", response_class=HTMLResponse, include_in_schema=False, name="styleguide")
def styleguide(request: Request) -> HTMLResponse:
    """The design-system page: tokens and components on `base.html`. Only available with `DEBUG`."""
    if not request.app.state.settings.debug:
        raise HTTPException(status_code=404)
    return request.app.state.templates.TemplateResponse(request, "dev/styleguide.html")
