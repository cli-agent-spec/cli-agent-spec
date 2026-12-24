import subprocess
import sys
from pathlib import Path

import pytest

import build_old_site_redirects as bosr

ROOT = Path(__file__).resolve().parents[1]
NOT_FOUND = "<!doctype html><html><head><title>404</title></head><body>Not found</body></html>"


def make_site(root: Path, pages: list[str]) -> Path:
    site = root / "site"
    for page in pages:
        path = site / page
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"<html><head></head><body>{page}</body></html>", encoding="utf-8")
    (site / "404.html").write_text(NOT_FOUND, encoding="utf-8")
    (site / "assets").mkdir(exist_ok=True)
    (site / "assets" / "app.js").write_text("", encoding="utf-8")
    (site / "sitemap.xml").write_text("<urlset/>", encoding="utf-8")
    return site


def old(site: Path, page: str) -> str:
    return (site / "cli-agent-spec" / page).read_text(encoding="utf-8")


def test_nested_page_redirects_to_its_new_address(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html", "challenges/01-critical/index.html"])
    bosr.build_redirects(site)
    page = old(site, "challenges/01-critical/index.html")
    assert '<meta http-equiv="refresh" content="0; url=/challenges/01-critical/">' in page
    assert '<meta name="robots" content="noindex">' in page
    assert '<a href="/challenges/01-critical/">' in page


def test_root_page_redirects_to_home(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html"])
    bosr.build_redirects(site)
    page = old(site, "index.html")
    assert '<meta http-equiv="refresh" content="0; url=/">' in page
    assert '<link rel="canonical" href="https://cli-agent-spec.github.io/">' in page


def test_redirect_script_keeps_the_fragment(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html", "guides/index.html"])
    bosr.build_redirects(site)
    assert '<script>location.replace("/guides/" + location.hash)</script>' in old(site, "guides/index.html")


def test_canonical_link_names_the_new_site(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html", "guides/index.html"])
    bosr.build_redirects(site)
    assert '<link rel="canonical" href="https://cli-agent-spec.github.io/guides/">' in old(site, "guides/index.html")


def test_plain_html_page_redirects_to_the_same_file(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html", "fixlayer.html"])
    bosr.build_redirects(site)
    page = old(site, "fixlayer.html")
    assert '<meta http-equiv="refresh" content="0; url=/fixlayer.html">' in page
    assert '<link rel="canonical" href="https://cli-agent-spec.github.io/fixlayer.html">' in page


def test_only_html_pages_get_redirects(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html"])
    bosr.build_redirects(site)
    written = sorted(p.relative_to(site / "cli-agent-spec").as_posix() for p in (site / "cli-agent-spec").rglob("*") if p.is_file())
    assert written == ["index.html"]


def test_paths_are_escaped(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html", 'a"b<c/index.html'])
    bosr.build_redirects(site)
    page = old(site, 'a"b<c/index.html')
    assert 'a"b<c' not in page
    assert "url=/a%22b%3Cc/" in page


def test_404_sends_old_addresses_home(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html"])
    bosr.build_redirects(site)
    text = (site / "404.html").read_text(encoding="utf-8")
    snippet = '<script>if (location.pathname.startsWith("/cli-agent-spec/")) location.replace("/")</script>'
    assert text == NOT_FOUND.replace("</head>", snippet + "</head>")


def test_refuses_missing_site_dir(tmp_path: Path) -> None:
    with pytest.raises(bosr.RedirectError, match="no site directory"):
        bosr.build_redirects(tmp_path / "site")


def test_refuses_missing_404(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html"])
    (site / "404.html").unlink()
    with pytest.raises(bosr.RedirectError, match="404.html"):
        bosr.build_redirects(site)
    assert not (site / "cli-agent-spec").exists()


def test_refuses_404_without_head_end(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html"])
    (site / "404.html").write_text("<html><body>Not found</body></html>", encoding="utf-8")
    with pytest.raises(bosr.RedirectError, match="</head>"):
        bosr.build_redirects(site)
    assert not (site / "cli-agent-spec").exists()


def test_refuses_404_that_already_redirects(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html"])
    bosr.build_redirects(site)
    (site / "cli-agent-spec").rename(tmp_path / "moved")
    with pytest.raises(bosr.RedirectError, match="already"):
        bosr.build_redirects(site)


def test_refuses_existing_old_prefix_dir(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html", "cli-agent-spec/index.html"])
    with pytest.raises(bosr.RedirectError, match="cli-agent-spec"):
        bosr.build_redirects(site)
    assert (site / "404.html").read_text(encoding="utf-8") == NOT_FOUND


def test_refuses_to_run_twice(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html"])
    bosr.build_redirects(site)
    with pytest.raises(bosr.RedirectError, match="cli-agent-spec"):
        bosr.build_redirects(site)


def test_refuses_to_overwrite_a_file(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html"])
    target = site / "cli-agent-spec" / "index.html"
    target.parent.mkdir()
    target.write_text("keep", encoding="utf-8")
    with pytest.raises(bosr.RedirectError, match="overwrite"):
        bosr.write_redirect(target, "/")
    assert target.read_text(encoding="utf-8") == "keep"


def test_cli_exits_1_with_a_message(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/build_old_site_redirects.py"), str(tmp_path / "site")],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 1
    assert result.stderr.startswith("error: no site directory")


def test_cli_writes_redirects(tmp_path: Path) -> None:
    site = make_site(tmp_path, ["index.html", "guides/index.html"])
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/build_old_site_redirects.py"), str(site)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    assert (site / "cli-agent-spec" / "guides" / "index.html").is_file()
