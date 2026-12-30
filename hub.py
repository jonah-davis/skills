"""One source directory per skill. No network, third-party packages or host SDKs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
PLUGINS = ROOT / "plugins"
REPO = "jonah-davis/skills"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
TEXT = {".md", ".py", ".json", ".yaml", ".yml", ".toml", ".sh", ".js", ".ts", ".ps1", ".txt"}
SECRET = re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?)[A-Za-z0-9_-]{24,}")


def require(test, reason):
    if not test:
        raise ValueError(str(reason))


def linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0)
                                     & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def name_ok(name):
    require(SLUG.fullmatch(name) and len(name) <= 64, f"Invalid skill name {name!r}")
    return name


def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def files(folder):
    """Require a plain, reviewed tree. Include all package bytes or fail closed."""
    result = {}
    def walk(base):
        require(base.is_dir() and not linked(base), f"Expected real directory {base}")
        for p in sorted(base.iterdir()):
            require(not linked(p), f"Link or reparse point {p}")
            require(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_ .-]*", p.name)
                    and not p.name.endswith((" ", ".")), f"Unsafe name {p}")
            if p.is_dir():
                if p.name == "__pycache__":
                    require(all(not linked(c) and c.is_file() and c.suffix == ".pyc"
                                for c in p.iterdir()), f"Unexpected cache contents {p}")
                    continue
                require(p.name not in {"node_modules", "venv"}, f"Local cache {p}")
                walk(p)
                continue
            require(p.is_file() and p.suffix.lower() in TEXT and p.stat().st_size <= 1_048_576,
                    f"Review file type or size {p}")
            key = p.relative_to(folder).as_posix()
            data = p.read_bytes()
            text = data.decode("utf8")
            require("\x00" not in text and not SECRET.search(text), f"Binary or possible credential in {p}")
            require(key == "SKILL.md" or p.name.lower() != "skill.md", f"Nested package {p}")
            require(key.casefold() not in {k.casefold() for k in result}, f"Case collision {p}")
            result[key] = data
    walk(folder)
    require("SKILL.md" in result, f"Missing SKILL.md in {folder}")
    return result


def fingerprint(payload):
    return hashlib.sha256(encode({k: hashlib.sha256(v).hexdigest()
                                 for k, v in sorted(payload.items())})).hexdigest()


def metadata(payload, name):
    text = payload["SKILL.md"].decode().replace("\r\n", "\n")
    parts = text.split("\n---\n", 1)
    require(text.startswith("---\n") and len(parts) == 2 and parts[1].strip(), "Missing frontmatter or instructions")
    def field(key):
        matches = re.findall("^" + key + r":[ \t]*(.*)$", parts[0], re.M)
        require(len(matches) == 1, f"Require one top-level {key}")
        return matches[0].strip().strip("'\"")
    require(field("name") == name_ok(name), "Skill and directory names differ")
    desc = field("description")
    require(desc and desc[0] not in "|>" and len(desc) <= 1024, "Use a one-line description of 1-1024 characters")
    return desc


def source(name):
    return PLUGINS / name_ok(name) / "skills" / name


def collect():
    rows = []
    for plugin in sorted(PLUGINS.iterdir()):
        require(plugin.is_dir() and not linked(plugin), f"Unexpected plugin {plugin}")
        n = name_ok(plugin.name)
        config = plugin / "plugin.json"
        require(not linked(config) and not linked(plugin / "skills"), "Linked source")
        meta = json.loads(config.read_bytes())
        require(meta["name"] == n and re.fullmatch(r"\d+\.\d+\.\d+", meta["version"]), "Plugin metadata mismatch")
        folder = source(n)
        require(list((plugin / "skills").iterdir()) == [folder], f"Unexpected siblings of {folder}")
        content = files(folder)
        rows.append(dict(name=n, version=meta["version"], description=metadata(content, n),
                         path=folder.relative_to(ROOT).as_posix(), sha256=fingerprint(content)))
    require(rows, "Empty catalog")
    return rows


def generated(rows):
    codex, claude = [], []
    output = {}
    for row in rows:
        n = row["name"]
        path = "./plugins/" + n
        codex.append(dict(name=n, source=dict(source="local", path=path),
                          policy=dict(installation="AVAILABLE", authentication="ON_INSTALL"),
                          category="Developer Tools" if n == "dynamic-swarm" else "Productivity"))
        claude.append(dict(name=n, source=path, description=row["description"]))
        output[path[2:] + "/.claude-plugin/plugin.json"] = dict(name=n, version=row["version"],
                                                               description=row["description"])
    output[".agents/plugins/marketplace.json"] = dict(name="jonah-davis", interface=dict(displayName="Jonah Davis Skills"), plugins=codex)
    output[".claude-plugin/marketplace.json"] = dict(name="jonah-davis", owner=dict(name="jonah-davis"), plugins=claude)
    output["catalog.json"] = dict(schema=1, repository=REPO, skills=rows)
    return {ROOT / k: encode(v) for k, v in output.items()}


def build(rows, apply=False):
    changes = []
    for dest, data in generated(rows).items():
        require(dest.resolve() == dest.absolute(), f"Linked generated path {dest}")
        if not dest.exists() or dest.read_bytes() != data:
            changes.append(str(dest.relative_to(ROOT)))
            if apply:
                dest.parent.mkdir(exist_ok=True, parents=True)
                dest.write_bytes(data)
    require(apply or not changes, "Stale generated files, run hub.py build: " + ", ".join(changes))
    return changes


def targets():
    home = Path.home()
    hermes = os.getenv("HERMES_HOME")
    if not hermes:
        win = home / "AppData" / "Local" / "hermes"
        hermes = win if os.name == "nt" and win.is_dir() else home / ".hermes"
    return {"agents": home / ".agents/skills", "claude": home / ".claude/skills",
            "hermes": Path(hermes) / "skills", "copilot": home / ".copilot/skills"}


def inventory(target, rows):
    """Discover loose and categorized skills without executing them or following links."""
    known = {row["name"]: row["sha256"] for row in rows}
    if not target.is_dir() or linked(target):
        print("missing or linked root", target)
        return
    for base, dirs, names in os.walk(target, onerror=lambda error: print("unreadable", error.filename)):
        folder = Path(base)
        for child in dirs[:]:
            subdir = folder / child
            if child.startswith(".") or child in {"node_modules", "__pycache__", "venv"}:
                dirs.remove(child)
            elif linked(subdir):
                dirs.remove(child)
                print("linked", subdir)
        if "SKILL.md" not in names:
            continue
        dirs.clear()
        try:
            payload = files(folder)
            metadata(payload, folder.name)
            digest = fingerprint(payload)
            status = "outside catalog" if folder.name not in known else (
                "matches" if known[folder.name] == digest else "differs")
            print(status, folder, digest[:12])
        except (OSError, ValueError) as exc:
            print("manual review", folder, exc)


def put(base, payload):
    for rel, data in payload.items():
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("xb") as stream:
            stream.write(data)


def install(row, target, apply=False):
    name = name_ok(row["name"])
    src = source(name)
    dest = target / name
    if os.path.lexists(dest) and linked(dest):
        require(dest.is_dir() and dest.samefile(src), f"Conflict, preserve existing link at {dest}")
        return "linked"
    project_dirs = {ROOT / host / "skills" for host in (".agents", ".claude", ".hermes")}
    require((ROOT not in dest.resolve().parents and dest.resolve() != ROOT)
            or target in project_dirs, "Do not install over the hub")
    receipt = target / ".skill-hub" / (name + ".json")
    require(receipt.resolve() == receipt.absolute(), f"Linked destination or receipt {receipt}")
    previous = None
    if os.path.lexists(dest):
        previous = fingerprint(files(dest))
        if previous == row["sha256"]:
            return "identical"
        require(receipt.is_file() and json.loads(receipt.read_bytes()) == {"repo": REPO, "sha256": previous},
                f"Conflict, preserve local work at {dest}")
    action = "update" if previous else "create"
    if not apply:
        return "would " + action
    payload = files(src)
    require(fingerprint(payload) == row["sha256"], "Source changed during install")
    receipt.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target, prefix=".hub-") as tmp:
        stage = Path(tmp) / "stage"
        # Keep the previous version outside automatic cleanup until commit succeeds.
        old = receipt.parent / (name + ".rollback")
        require(not os.path.lexists(old), f"Unfinished update, inspect {old}")
        put(stage, payload)
        require(fingerprint(files(stage)) == row["sha256"], "Copy verification failed")
        stamp = Path(tmp) / "new.json"
        stamp.write_bytes(encode(dict(repo=REPO, sha256=row["sha256"])))
        if previous:
            require(fingerprint(files(dest)) == previous, "Destination changed during update")
            dest.rename(old)
        try:
            require(not os.path.lexists(dest), "Target already exists")
            stage.rename(dest)
            try:
                stamp.replace(receipt)
            except BaseException:
                dest.rename(stage)
                raise
        except BaseException:
            if previous and not os.path.lexists(dest):
                old.rename(dest)
            raise
        if previous:
            require(fingerprint(files(old)) == previous, f"Changed backup retained at {old}")
            old.rename(Path(tmp) / "retired")
    return action + "d"


def add(folder, digest):
    """Preview or import a single, explicitly reviewed new skill. Never run its code."""
    name = name_ok(folder.name)
    dest = source(name)
    require(not os.path.lexists(PLUGINS / name), "Already registered. Edit the canonical package.")
    payload = files(folder)
    description = metadata(payload, name)
    observed = fingerprint(payload)
    if not digest:
        print(json.dumps(dict(name=name, files=sorted(payload), sha256=observed), indent=2))
        return
    require(digest == observed, "Review digest mismatch")
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        plugin = Path(tmp) / name
        put(plugin / "skills" / name, payload)
        (plugin / "plugin.json").write_bytes(encode(dict(name=name, description=description,
            version="1.0.0", repository="https://github.com/" + REPO)))
        plugin.rename(dest.parents[1])
    build(collect(), True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="cmd", required=True)
    for cmd in ("list", "check", "build"):
        sub.add_parser(cmd)
    imp = sub.add_parser("add")
    imp.add_argument("folder", type=Path)
    imp.add_argument("--reviewed-sha256")
    ins = sub.add_parser("install")
    for parser in (ins, sub.add_parser("inventory")):
        parser.add_argument("--host", choices=targets(), action="append", default=[])
        parser.add_argument("--target", type=Path, action="append", default=[])
    ins.add_argument("--only", action="append", default=[])
    ins.add_argument("--apply", action="store_true")
    args = cli.parse_args()
    if args.cmd == "add":
        return add(args.folder, args.reviewed_sha256)
    rows = collect()
    build(rows, args.cmd == "build")
    if args.cmd == "inventory":
        roots = [targets()[h] for h in args.host] + args.target
        for folder in roots or targets().values():
            inventory(folder.expanduser().absolute(), rows)
        return
    if args.cmd == "install":
        destinations = [targets()[h] for h in args.host] + args.target
        require(destinations and not set(args.only).difference(r["name"] for r in rows), "Choose targets and known skills")
        failures = []
        for target in destinations:
            for row in rows:
                if args.only and row["name"] not in args.only:
                    continue
                try:
                    if target == targets()["hermes"] and target.is_dir():
                        aliases = [p / row["name"] for p in target.iterdir()
                                   if not p.name.startswith(".") and not linked(p)
                                   and (p / row["name"] / "SKILL.md").is_file()]
                        require(not aliases, f"Existing categorized copy retained: {aliases}")
                    print(install(row, target.expanduser().absolute(), args.apply), target / row["name"])
                except (ValueError, OSError, KeyError) as e:
                    failures.append(str(e))
        require(not failures, "\n".join(failures))
    else:
        for row in rows:
            print(row["name"], row["version"], row["path"], row["sha256"][:12])


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError) as exc:
        sys.exit(str(exc))
