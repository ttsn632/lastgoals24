"""Start the server with sensible defaults: `uv run python -m backend`.

Options: `--host`, `--port`, `--reload` (restart on code changes).
"""

from __future__ import annotations

import argparse

import uvicorn

GRACEFUL_SHUTDOWN_SECONDS = 2
"""SSE connections never end on their own, so do not wait for them on shutdown."""


def main() -> None:
    """Parse the command line and run uvicorn."""
    parser = argparse.ArgumentParser(description="Lastgoals24 server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="restart on code changes")
    args = parser.parse_args()
    uvicorn.run(
        "backend.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
    )


if __name__ == "__main__":
    main()
