"""Static frontend with versioned JS and CSS URLs (`/js/app.js?v=<hash>`).

After a deploy a browser or CDN may still hold some of the old files. ES modules
from two deploys do not fit together (a missing export stops the whole page), so
every reference to a script or stylesheet carries a hash of all of them: in the
HTML and in the `import` statements between the modules. A new deploy therefore
means new URLs for all files at once.

The files on disk stay plain, there is no build step; the version is added while
serving. Changed files are picked up without a restart.
"""

from __future__ import annotations

import hashlib
import os
import re
from functools import lru_cache
from pathlib import Path

from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.staticfiles import NotModifiedResponse, StaticFiles
from starlette.types import Scope

_MEDIA_TYPES = {".html": "text/html", ".js": "text/javascript"}
_HTML_REFERENCE = re.compile(r"""(\b(?:href|src)="/(?:js|css)/[^"?#]+\.(?:js|css))(?=")""")
_JS_IMPORT = re.compile(
    r"""(\b(?:from\s*|import\s*\(?\s*)(?P<quote>["'])\.{1,2}/[^"'?#\n]+\.js)(?=(?P=quote))"""
)


def add_version(text: str, suffix: str, version: str) -> str:
    """Append `?v=<version>` to the script and stylesheet references in a file."""
    pattern = _HTML_REFERENCE if suffix == ".html" else _JS_IMPORT
    return pattern.sub(rf"\g<1>?v={version}", text)


def asset_version(directory: Path) -> str:
    """Short hash over the names and contents of all JS and CSS files."""
    files = sorted(
        path for path in directory.rglob("*") if path.suffix in (".js", ".css") and path.is_file()
    )
    stats = [(path, path.stat()) for path in files]
    return _hash_files(
        directory, tuple((path, stat.st_mtime_ns, stat.st_size) for path, stat in stats)
    )


@lru_cache(maxsize=8)
def _hash_files(directory: Path, files: tuple[tuple[Path, int, int], ...]) -> str:
    """Hash the files; modification time and size are only there as the cache key."""
    digest = hashlib.sha256()
    for path, _, _ in files:
        content = path.read_bytes()
        digest.update(f"{path.relative_to(directory).as_posix()}\0{len(content)}\0".encode())
        digest.update(content)
    return digest.hexdigest()[:12]


class VersionedStaticFiles(StaticFiles):
    """`StaticFiles` that adds the asset version to HTML and JS files."""

    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        """Serve HTML and JS with versioned references, everything else as it is."""
        path = Path(full_path)
        media_type = _MEDIA_TYPES.get(path.suffix)
        if media_type is None or self.directory is None:
            return super().file_response(full_path, stat_result, scope, status_code)
        version = asset_version(Path(self.directory))
        body = add_version(path.read_text(encoding="utf-8"), path.suffix, version).encode()
        etag = f'"{hashlib.sha256(body).hexdigest()[:32]}"'
        response = Response(body, status_code, {"ETag": etag}, media_type)
        if self.is_not_modified(response.headers, Headers(scope=scope)):
            return NotModifiedResponse(response.headers)
        return response
