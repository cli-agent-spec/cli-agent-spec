# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Write redirect pages for the site's old address under /cli-agent-spec/.

The site used to be served at https://cli-agent-spec.github.io/cli-agent-spec/. Once that
copy is turned off, the organization site serves the old paths, so the built site needs a
page there for each new one. For every HTML page site/<path> (404.html and anything under
site/cli-agent-spec/ excluded) this writes site/cli-agent-spec/<path>, a page that redirects
to /<path> (an index.html to its directory, keeping the #fragment). An old address with no
matching page reaches 404.html, which gets a script that sends it to the home page.

The script runs once per build: it refuses a site where site/cli-agent-spec/ already exists
or 404.html already holds the redirect.

Usage:
  uv run scripts/build_old_site_redirects.py [SITE_DIR]   default SITE_DIR: site

Exit codes: 0 success, 1 the site cannot take the redirects, 2 usage error.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path
from urllib.parse import quote

SITE_URL = "https://cli-agent-spec.github.io"
OLD_PREFIX = "cli-agent-spec"
NOT_FOUND_PAGE = "404.html"
NOT_FOUND_SCRIPT = (
    f'<script>if (location.pathname.startsWith("/{OLD_PREFIX}/")) location.replace("/")</script>'
)
HEAD_END = "</head>"


class RedirectError(Exception):
    """The built site cannot take the old-address redirects."""


def target_url(relative: Path) -> str:
    """The new site's path for a page at site/<relative>."""
    if relative.name == "index.html":
        parent = relative.parent.as_posix()
        path = "/" if parent == "." else f"/{parent}/"
    else:
        path = f"/{relative.as_posix()}"
    return quote(path, safe="/")


def redirect_page(target: str) -> str:
    attr = html.escape(target)
    canonical = html.escape(SITE_URL + target)
    script_target = json.dumps(target).replace("<", "\\u003c")
    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        "<title>Redirecting</title>\n"
        '<meta name="robots" content="noindex">\n'
        f'<link rel="canonical" href="{canonical}">\n'
        f"<script>location.replace({script_target} + location.hash)</script>\n"
        f'<meta http-equiv="refresh" content="0; url={attr}">\n'
        "</head>\n"
        f'<body><p>This page moved to <a href="{attr}">{canonical}</a>.</p></body>\n'
        "</html>\n"
    )


def write_redirect(path: Path, target: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(redirect_page(target))
    except FileExistsError as error:
        raise RedirectError(f"a redirect would overwrite {path}") from error


def pages(site: Path) -> list[Path]:
    """Every HTML page of the build, relative to the site, except 404.html."""
    return sorted(
        path.relative_to(site)
        for path in site.rglob("*.html")
        if path.is_file() and path.relative_to(site) != Path(NOT_FOUND_PAGE)
    )


def build_redirects(site: Path) -> int:
    """Write the redirects and the 404 script; return the number of redirect pages."""
    if not site.is_dir():
        raise RedirectError(f"no site directory at {site}")
    old_root = site / OLD_PREFIX
    if old_root.exists():
        raise RedirectError(f"{old_root} already exists: a page of the build or an earlier run holds the old prefix")
    not_found = site / NOT_FOUND_PAGE
    if not not_found.is_file():
        raise RedirectError(f"no {NOT_FOUND_PAGE} in {site}")
    text = not_found.read_text(encoding="utf-8")
    if NOT_FOUND_SCRIPT in text:
        raise RedirectError(f"{not_found} already holds the old-address redirect")
    if HEAD_END not in text:
        raise RedirectError(f"{not_found} has no {HEAD_END}")

    found = pages(site)
    for relative in found:
        write_redirect(old_root / relative, target_url(relative))
    not_found.write_text(text.replace(HEAD_END, NOT_FOUND_SCRIPT + HEAD_END, 1), encoding="utf-8")
    return len(found)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("site", nargs="?", default="site", type=Path, help="the built site directory (default: site)")
    args = parser.parse_args(argv)

    try:
        count = build_redirects(args.site)
    except RedirectError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"wrote {count} redirect pages under {args.site / OLD_PREFIX} and the {NOT_FOUND_PAGE} redirect")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
