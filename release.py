"""Publish the reviewed local tree to the public skills hub using only gh api for writes."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

SOURCE = Path(__file__).resolve().parent
REPO = "jonah-davis/skills"
API = f"repos/{REPO}"


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def git(folder, *args):
    return subprocess.check_output(["git", "-C", str(folder), *args]).decode("utf-8").strip()


def prepare(tree):
    require(re.fullmatch("[a-f0-9]{40}", tree) and git(SOURCE, "rev-parse", "HEAD^{tree}") == tree,
            "Unexpected source tree. Review the local revision first.")
    require(not git(SOURCE, "status", "--porcelain"), "Review local changes before publishing.")
    entries = []
    for line in git(SOURCE, "ls-tree", "-r", tree).splitlines():
        desc, name = line.split("\t", 1)
        mode, kind, oid = desc.split()
        require(mode == "100644" and kind == "blob" and not name.startswith('"'), "Unexpected object: " + name)
        require(name in {"AGENTS.md", "CLAUDE.md", "README.md", "catalog.json", "hub.py", "release.py",
                         ".gitignore", ".gitattributes", ".agents/plugins/marketplace.json",
                         ".claude-plugin/marketplace.json", ".github/workflows/checks.yml"}
                or name.startswith(("plugins/", "tests/", "docs/")), "Unexpected path: " + name)
        body = subprocess.check_output(["git", "-C", str(SOURCE), "cat-file", "blob", oid])
        require(len(body) <= 1048576 and b"\0" not in body, "Unexpected file: " + name)
        entries.append(dict(path=name, type=kind, mode=mode, content=body.decode("utf8")))
    require(entries, "Empty package.")
    return entries


def find_gh():
    found = shutil.which("gh")
    if found:
        return found
    for key in ("ProgramFiles", "LOCALAPPDATA"):
        if os.getenv(key):
            for rel in ("GitHub CLI/gh.exe", "Programs/GitHub CLI/gh.exe", "Microsoft/WinGet/Links/gh.exe"):
                f = Path(os.environ[key]) / rel
                if f.is_file():
                    return str(f)


def api_client(gh):
    def api(path, method="GET", body=None):
        args = [gh, "api", "--hostname", "github.com", "--method", method, path]
        data = None
        if body is not None:
            args += ["--input", "-"]
            data = json.dumps(body, ensure_ascii=True).encode("ascii")
        response = subprocess.run(args, input=data, stdout=subprocess.PIPE, check=True)
        return json.loads(response.stdout)
    return api


def publish(api, entries, base, tree):
    require(api("user")["login"] == "jonah-davis", "Select the jonah-davis GitHub account first.")
    repo = api(API)
    require(repo["full_name"] == REPO and repo["visibility"] == "public"
            and repo["default_branch"] == "main", "Wrong repository, visibility or branch.")
    head = api(API + "/commits/main")
    if head["commit"]["tree"]["sha"] == tree:
        return head["sha"]
    require(head["sha"] == base, "Remote main changed. No files uploaded.")
    result = api(API + "/git/trees", "POST",
                 {"base_tree": head["commit"]["tree"]["sha"], "tree": entries})
    require(result["sha"] == tree, "Content mismatch. Remote branch left unchanged.")
    commit = api(API + "/git/commits", "POST", {
        "message": "Publish verified cross-host skill packages and catalog",
        "parents": [base], "tree": tree})
    api(API + "/git/refs/heads/main", "PATCH", {"sha": commit["sha"], "force": False})
    live = api(API + "/commits/main")
    require(live["sha"] == commit["sha"] and live["commit"]["tree"]["sha"] == tree,
            "Remote verification failed. Inspect GitHub before retrying.")
    return live["sha"]


def run(base, tree, upload):
    require(re.fullmatch("[a-f0-9]{40}", base), "Invalid base commit.")
    entries = prepare(tree)
    print(f"Verified {len(entries)} files for {REPO}, local tree {tree}.", flush=True)
    gh = find_gh()
    require(gh, "GitHub CLI is required.")
    subprocess.run([sys.executable, "-B", "hub.py", "check"], cwd=SOURCE, check=True)
    subprocess.run([gh, "skill", "publish", ".", "--dry-run"], cwd=SOURCE, check=True)
    if not upload:
        print("Local check only. No uploads or configuration changes.")
        return
    subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
                   cwd=SOURCE, check=True)
    require(entries == prepare(tree), "Source changed during checks.")
    commit = publish(api_client(gh), entries, base, tree)
    print(f"Verified https://github.com/{REPO}/commit/{commit}", flush=True)
    return commit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Expected public main commit SHA")
    parser.add_argument("--tree", required=True, help="Reviewed full local Git tree SHA")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    run(args.base, args.tree, args.publish)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"Command failed ({exc.returncode}): {exc.cmd[0]} {exc.cmd[1]}")
    except OSError as exc:
        sys.exit(str(exc))
