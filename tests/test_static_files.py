"""Tests for the versioned JS and CSS URLs of the frontend."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from backend.config import PROJECT_ROOT, Settings
from backend.main import create_app
from backend.providers import MockProvider
from backend.static_files import add_version
from tests.conftest import NOW


@pytest.fixture
def frontend(tmp_path: Path) -> Path:
    return Path(shutil.copytree(PROJECT_ROOT / "frontend", tmp_path / "frontend"))


@pytest.fixture
def app(frontend: Path) -> FastAPI:
    settings = Settings(_env_file=None, frontend_dir=frontend)  # type: ignore[call-arg]
    return create_app(settings, MockProvider(seed=1, clock=lambda: NOW), start_poller=False)


def client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def loaded_urls(http: httpx.AsyncClient) -> set[str]:
    """Every script and stylesheet URL a browser requests, following the imports.

    Includes the account area, which app.js imports only when it is switched on and
    which adds its stylesheet itself, with the version of its own URL.
    """
    html = (await http.get("/")).text
    urls = set(re.findall(r'(?:href|src)="(/[^"]+\.(?:js|css)[^"]*)"', html))
    todo = [url for url in urls if ".js" in url]
    while todo:
        url = todo.pop()
        response = await http.get(url)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/javascript")
        for name in re.findall(r'new URL\("\.\.(/css/[^"]+)"', response.text):
            urls.add(f"{name}?{url.partition('?')[2]}")
        for name in re.findall(r'(?:from |import\()"\./([^"]+)"', response.text):
            if (imported := f"/js/{name}") not in urls:
                urls.add(imported)
                todo.append(imported)
    return urls


async def test_every_script_and_stylesheet_url_carries_the_same_version(
    app: FastAPI, frontend: Path
) -> None:
    async with client(app) as http:
        urls = await loaded_urls(http)
    files = {f"/{p.relative_to(frontend).as_posix()}" for p in frontend.rglob("*.[jc]s*")}
    # Each file under exactly one URL: a second one would load the module twice.
    assert sorted(url.split("?")[0] for url in urls) == sorted(files)
    versions = {url.partition("?v=")[2] for url in urls}
    assert len(versions) == 1
    assert re.fullmatch(r"[0-9a-f]{12}", versions.pop())


@pytest.mark.parametrize("changed", ["js/format.js", "css/theme.css"])
async def test_one_changed_file_gives_every_url_a_new_version(
    app: FastAPI, frontend: Path, changed: str
) -> None:
    async with client(app) as http:
        before = await loaded_urls(http)
        assert await loaded_urls(http) == before
        with (frontend / changed).open("a") as file:
            file.write("/* next deploy */")
        after = await loaded_urls(http)
    assert len(after) == len(before)
    assert not before & after


async def test_unchanged_files_are_revalidated_with_304(app: FastAPI, frontend: Path) -> None:
    async with client(app) as http:
        for path in ("/", "/js/app.js", "/css/style.css"):
            first = await http.get(path)
            assert first.headers["cache-control"] == "no-cache"
            headers = {"If-None-Match": f"W/{first.headers['etag']}"}  # weak: gzip by a CDN
            assert (await http.get(path, headers=headers)).status_code == 304
        page = await http.get("/")
        with (frontend / "js/format.js").open("a") as file:
            file.write("// next deploy")
        again = await http.get("/", headers={"If-None-Match": page.headers["etag"]})
    assert again.status_code == 200


def test_only_local_scripts_and_stylesheets_get_a_version() -> None:
    html = '<link href="/css/a.css"><link href="/favicon.svg"><script src="https://x.de/js/b.js">'
    assert add_version(html, ".html", "1") == html.replace("a.css", "a.css?v=1")
    js = 'import { a } from \'./a.js\';\nimport "../b.js";\nawait import("./c.js");\nf("./d.js");'
    expected = (
        js.replace("a.js", "a.js?v=1").replace("b.js", "b.js?v=1").replace("c.js", "c.js?v=1")
    )
    assert add_version(js, ".js", "1") == expected
