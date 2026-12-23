"""Command line: `datalens` serves the app; `datalens load FILE...` imports files."""

import argparse
import logging
import os
from pathlib import Path

from .ingest import IngestError, ingest
from .store import Workspace

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        key, sep, value = line.partition("=")
        value = value.split(" #")[0].strip().strip("\"'")
        if sep and value and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="datalens", description="Evidence-first AI data analyst")
    parser.add_argument("--data", default=os.environ.get("DATALENS_DATA", "data"), help="workspace folder")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("load", help="import files into the workspace").add_argument("files", nargs="+", type=Path)
    args = parser.parse_args(argv)
    load_env(Path(".env"))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    workspace = Workspace(args.data)

    if args.command == "load":
        for file in args.files:
            try:
                for d in ingest(workspace, file, file.name):
                    print(f"loaded {d['name']}: {d['rows']:,} rows")
            except (IngestError, OSError) as exc:
                raise SystemExit(f"error: {exc}") from exc
        return

    if args.host not in LOOPBACK and not os.environ.get("DATALENS_TOKEN"):
        raise SystemExit("Refusing to listen beyond this machine without DATALENS_TOKEN set.")
    import uvicorn

    from .api import create_app

    uvicorn.run(create_app(workspace), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
