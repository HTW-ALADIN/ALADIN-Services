from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path

ROUTES = {
    "isomorphism": "/v1/isomorphism/check",
    "edit-distance": "/v1/edit-distance",
    "mapping": "/v1/mappings",
    "catalogue-feedback": "/v1/feedback/catalogue",
    "llm-feedback": "/v1/feedback/llm",
    "normalize-labels": "/v1/labels/normalize",
    "validate-notation": "/v1/notations/validate",
    "transform-notation": "/v1/notations/transform",
}


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="graph-assessment")
    commands = root.add_subparsers(dest="command", required=True)
    for command in ROUTES:
        subcommand = commands.add_parser(command)
        subcommand.add_argument("request", help="JSON file or '-' for standard input")
    commands.add_parser("health")
    return root


def read_json(source: str) -> bytes:
    if source == "-":
        raw = sys.stdin.buffer.read()
    else:
        raw = Path(source).read_bytes()
    json.loads(raw)
    return raw


def run(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    base_url = os.getenv("GRAPH_ASSESSMENT_BASE_URL", "http://127.0.0.1:8080").rstrip("/")
    route = "/health" if args.command == "health" else ROUTES[args.command]
    try:
        body = None if args.command == "health" else read_json(args.request)
        request = urllib.request.Request(
            base_url + route,
            data=body,
            headers={"Content-Type": "application/json"} if body is not None else {},
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            sys.stdout.buffer.write(response.read())
            sys.stdout.write("\n")
            return 0
    except urllib.error.HTTPError as exc:
        sys.stderr.buffer.write(exc.read())
        sys.stderr.write("\n")
        return 3
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
