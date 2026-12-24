"""The panel's page: nothing a model wrote can run in it, and it loads nothing from anywhere else."""

import re
from pathlib import Path

import pytest

UI = Path(__file__).parent.parent / "harness" / "panel" / "ui"
BUILT = Path(__file__).parent.parent / "harness" / "panel" / "static"
SOURCES = sorted((UI / "src").glob("*.js")) + [UI / "src" / "app.css", UI / "index.html"]

# Each of these would put text in as HTML, or run it.
BANNED = ["unsafeHTML", "unsafeSVG", "unsafeMathML", "unsafeStatic", "innerHTML", "outerHTML",
          "insertAdjacentHTML", "document.write", "eval(", "new Function", "createContextualFragment"]


def test_there_is_source_to_check():
    assert len(SOURCES) >= 8


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_nothing_is_put_in_as_html(path):
    text = path.read_text()
    for word in BANNED:
        assert word not in text, f"{path.name} uses {word}"


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_nothing_comes_from_elsewhere(path):
    assert not re.search(r"https?://", path.read_text()), f"{path.name} names another site"


def test_packages_are_pinned_exactly():
    import json
    package = json.loads((UI / "package.json").read_text())
    for name, version in package["devDependencies"].items():
        assert re.fullmatch(r"\d+\.\d+\.\d+", version), f"{name} isn't pinned: {version}"
    lock = json.loads((UI / "package-lock.json").read_text())
    for name, entry in lock["packages"].items():
        if name and not entry.get("inBundle"):  # bundled ones ride inside a package that has a hash
            assert entry.get("integrity", "").startswith("sha512-"), f"{name} has no hash in the lockfile"
            assert entry.get("resolved", "").startswith("https://registry.npmjs.org/"), f"{name} comes from elsewhere"


@pytest.mark.skipif(not (BUILT / "app.js").exists(), reason="built only inside the Docker image")
def test_the_built_page_loads_nothing_from_elsewhere():
    css = (BUILT / "app.css").read_text()
    for url in re.findall(r"url\(([^)]*)\)", css):
        assert url.strip("'\"").startswith(("data:", "%23", "#")), url
    assert "@import" not in css
    page = (BUILT / "index.html").read_text()
    assert re.findall(r'(?:src|href)="([^"]+)"', page) == ["/static/app.css", "/static/app.js"]
    script = (BUILT / "app.js").read_text()
    assert not re.search(r"\bimport\s*\(", script) and not re.search(r'from\s*"https?:', script)


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_no_inline_styles(path):
    # The panel's content security policy (style-src 'self') drops them, so they'd silently do nothing.
    assert not re.search(r"\sstyle=", path.read_text()), f"{path.name} sets an inline style: use a class in app.css"
