#!/usr/bin/env python3
"""Validate a Git source snapshot and the actual Compose build contexts."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

INFRA = Path(__file__).resolve().parents[1]
REPOS = ("infra", "stellcodex", "stell-ai", "orchestra")
SERVICES = {"frontend", "backend", "worker", "stellai", "orchestra", "postgres", "redis", "minio"}
SHA = re.compile(r"[0-9a-f]{40}")


def git(path, *args):
    try:
        return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Git check failed for {path}") from exc


def load_manifest(root):
    inventory = json.loads((root / "repos.lock.json").read_text(encoding="utf-8"))
    release = json.loads((root / "system.release.json").read_text(encoding="utf-8"))
    entries = inventory["repositories"]
    repos = {entry["name"]: entry for entry in entries}
    pins = release["repositories"]
    if set(repos) != set(REPOS) or len(entries) != len(REPOS) or set(pins) != set(REPOS):
        raise ValueError("Inventory and release must each name exactly the four runtime repositories")
    for name in REPOS:
        entry, pinned = repos[name], pins[name]
        repository = f"stellcodex/{name}"
        if (entry["repo"] != f"https://github.com/{repository}.git"
                or pinned["repo"] != repository
                or pinned["branch"] != entry["default_branch"]
                or pinned["role"] != entry["role"]):
            raise ValueError(f"Inventory and release disagree for {name}")
        if name == "infra":
            if pinned.get("commit") != "self":
                raise ValueError("The infra pin must be 'self' (the commit containing this manifest)")
        elif not SHA.fullmatch(pinned.get("commit", "")):
            raise ValueError(f"The release requires a full commit SHA for {name}")
    return repos, pins


def verify_checkout(path, expected):
    if not path.is_dir() or Path(git(path, "rev-parse", "--show-toplevel")).resolve() != path.resolve():
        raise ValueError(f"Not a Git repository root: {path}")
    head = git(path, "rev-parse", "HEAD")
    if head != expected:
        raise ValueError(f"{path}: checked out {head}, expected {expected}; use a separate pinned checkout")
    if git(path, "status", "--porcelain", "--untracked-files=normal"):
        raise ValueError(f"{path}: checkout is not clean; preserve your work and use a clean checkout")
    return head


def bootstrap(workspace, repos, pins, rolling):
    workspace.mkdir(parents=True, exist_ok=True)
    if not rolling:
        verify_checkout(INFRA, git(INFRA, "rev-parse", "HEAD"))
    for name in REPOS[1:]:
        path = workspace / name
        if path.exists():
            if not rolling:
                verify_checkout(path, pins[name]["commit"])
            print(f"Keeping existing {path}")
            continue
        url = repos[name]["repo"]
        if rolling:
            subprocess.run(["git", "clone", "--branch", repos[name]["default_branch"], url, str(path)], check=True)
        else:
            path.mkdir()
            git(path, "init", "-q")
            git(path, "remote", "add", "origin", url)
            git(path, "fetch", "--depth", "1", "origin", pins[name]["commit"])
            git(path, "checkout", "--detach", "FETCH_HEAD")
            verify_checkout(path, pins[name]["commit"])
            print(f"Checked out {name} at {pins[name]['commit']}")


def verify_compose(services, infra, pins):
    absent = SERVICES - services.keys()
    if absent:
        raise ValueError(f"Required Compose services missing: {', '.join(sorted(absent))}")

    def build(service):
        config = services[service].get("build")
        if not isinstance(config, dict) or not config.get("context"):
            raise ValueError(f"{service}: expected a local Docker build context")
        context = Path(config["context"])
        if not context.is_absolute():
            raise ValueError(f"{service}: use a resolved absolute build context")
        return context.resolve(), config.get("dockerfile", "Dockerfile")

    product, _ = build("frontend")
    stell_ai, _ = build("stellai")
    orchestra, _ = build("orchestra")
    for service, expected in {
        "frontend": (product, "frontend/Dockerfile"),
        "backend": (product / "backend", "Dockerfile.backend"),
        "worker": (product / "backend", "Dockerfile.worker"),
        "stellai": (stell_ai, "Dockerfile"),
        "orchestra": (orchestra, "Dockerfile"),
    }.items():
        dockerfile = expected[0] / expected[1]
        if build(service) != expected or not dockerfile.is_file():
            raise ValueError(f"{service}: missing or unexpected Dockerfile/build context")
        git(expected[0], "ls-files", "--error-unmatch", "--", expected[1])

    resolved = {"infra": git(infra, "rev-parse", "HEAD")}
    roots = {"infra": infra, "stellcodex": product, "stell-ai": stell_ai, "orchestra": orchestra}
    for name in REPOS:
        resolved[name] = verify_checkout(roots[name], resolved.get(name) or pins[name]["commit"])
    return resolved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="validate release and repository inventory")
    setup = commands.add_parser("bootstrap", help="clone missing repositories; never reset existing ones")
    setup.add_argument("--workspace", type=Path, default=INFRA.parent)
    mode = setup.add_mutually_exclusive_group()
    mode.add_argument("--locked", action="store_true", help="select the release commits (default)")
    mode.add_argument("--rolling", action="store_true", help="select current development branches")
    commands.add_parser("verify-compose", help="verify resolved canonical Compose JSON from stdin")
    args = parser.parse_args()
    try:
        repos, pins = load_manifest(INFRA)
        if args.command == "bootstrap":
            bootstrap(args.workspace.resolve(), repos, pins, args.rolling)
        elif args.command == "verify-compose":
            config = json.load(sys.stdin)
            print(json.dumps(verify_compose(config["services"], INFRA, pins), indent=2))
        else:
            print("Release and repository inventory agree.")
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        print(f"Release validation failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
