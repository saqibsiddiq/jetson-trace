"""Read-only public deployment of the same catalog server used locally."""

from urllib.parse import parse_qs, urlsplit

from agent.catalog import DEFAULT_WORKBOOK, Catalog
from agent.server import build_handler
from agent.tools import Tools

_catalog_handler = build_handler(
    Tools(Catalog()),
    DEFAULT_WORKBOOK.parents[1] / "datasheets",
    DEFAULT_WORKBOOK.parent,
    public=True,
)


class handler(_catalog_handler):
    """Vercel discovers this top-level HTTP handler class at build time."""

    def parse_request(self):
        if not super().parse_request():
            return False
        # The function receives its rewritten URL. Restore the original route
        # before dispatching through the server's fixed set of endpoints.
        url = urlsplit(self.path)
        if url.path in ("/api/index", "/api/index.py", "/api"):
            route = parse_qs(url.query).get("_route", [""])[0]
            self.path = "/" + route.lstrip("/") + "?" + url.query
        return True
