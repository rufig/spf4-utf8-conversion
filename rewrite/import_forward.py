"""Import source commits that are newer than the mapped mirror tip.

The source repository is never modified. Each imported commit is the whole
transformed tree, written with git commit-tree.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TypedDict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rewrite"))

from spf_rewrite.roles import (
    AuthorDate, AuthorName, BlobBytes, BlobId, CommitId, CommitMap, Entries,
    MessageBytes, ParentFiles, Rendered, TreeId,
)
from spf_rewrite.rules import Lists, Stop
from spf_rewrite.sourceguard import SOURCE, TARGET, git_read, refuse_write, target_maps
from spf_rewrite.transform import Engine, stamp_from, tree_message

ZERO: CommitId = "0" * 40


class CommitMeta(TypedDict):
    author: AuthorName
    email: str
    adate: AuthorDate
    committer: AuthorName
    cemail: str
    cdate: AuthorDate
    parents: list[CommitId]
    message: MessageBytes


def source_git(*args: str) -> bytes:
    return subprocess.check_output(git_read(SOURCE, *args), stderr=subprocess.DEVNULL)


def git(repo: Path, *args: str, check: bool = True, env: dict[str, str] | None = None, input_bytes: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    refuse_write(repo)
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=False, capture_output=True, env=env, input=input_bytes,
    )
    if check and proc.returncode != 0:
        raise SystemExit(proc.stderr.decode("utf-8", "replace"))
    return proc


def load_map(path: Path) -> CommitMap:
    mapping = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        old, new = line.split()
        mapping[old] = new
    return mapping


def ls_tree(repo: Path, commit: CommitId) -> Entries:
    text = subprocess.check_output(["git", "-C", str(repo), "ls-tree", "-r", "-z", commit])
    entries = {}
    for row in text.split(b"\0"):
        if not row:
            continue
        meta, path = row.split(b"\t", 1)
        mode, kind, oid = meta.split()
        if kind != b"blob":
            continue
        entries[path.decode("utf-8", "surrogateescape")] = (oid.decode("ascii"), mode.decode("ascii"))
    return entries


def meta(repo: Path, commit: CommitId) -> CommitMeta:
    text = source_git(
        "log", "-1", "--format=%an%n%ae%n%ad%n%cn%n%ce%n%cd%n%P%n%B",
        "--date=raw", commit,
    )
    lines = text.decode("utf-8", "surrogateescape").split("\n")
    author, email, adate, committer, cemail, cdate, parents = lines[:7]
    message = "\n".join(lines[7:])
    if message.endswith("\n"):
        body = message.encode("utf-8", "surrogateescape")
    else:
        body = (message + "\n").encode("utf-8", "surrogateescape")
    return {
        "author": author, "email": email, "adate": adate,
        "committer": committer, "cemail": cemail, "cdate": cdate,
        "parents": parents.split(), "message": body,
    }


def write_tree(mirror: Path, rendered: Rendered) -> TreeId:
    index = tempfile.NamedTemporaryFile(prefix="spf-index-", delete=False)
    index.close()
    env = os.environ.copy()
    env["GIT_INDEX_FILE"] = index.name
    try:
        git(mirror, "read-tree", "--empty", env=env)
        for path, (data, mode) in sorted(rendered.items()):
            oid = git(mirror, "hash-object", "-w", "--stdin", input_bytes=data).stdout.strip().decode("ascii")
            git(mirror, "update-index", "--add", "--cacheinfo", f"{mode},{oid},{path}", env=env)
        return git(mirror, "write-tree", env=env).stdout.strip().decode("ascii")
    finally:
        Path(index.name).unlink(missing_ok=True)


def parent_text(mirror: Path, ancestor: CommitId | None) -> ParentFiles:
    """Rewritten text of the mirror parent, keyed by final path."""
    if not ancestor:
        return {}
    listing = git(mirror, "ls-tree", "-r", "-z", ancestor).stdout
    files = {}
    for row in listing.split(b"\0"):
        if not row:
            continue
        meta, path = row.split(b"\t", 1)
        mode, kind, oid = meta.split()
        if kind != b"blob" or mode.startswith(b"120"):
            continue
        data = git(mirror, "cat-file", "-p", oid.decode()).stdout
        try:
            files[path.decode("utf-8", "surrogateescape")] = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
    return files


def import_commit(engine: Engine, mirror: Path, commit: CommitId, mapping: CommitMap) -> CommitId:
    info = meta(SOURCE, commit)
    parents = info["parents"]
    mirror_parents = []
    for parent in parents:
        mapped = mapping.get(parent)
        if not mapped or mapped == ZERO:
            raise Stop(f"source parent {parent} is not in the commit map")
        mirror_parents.append(mapped)
    ancestor = mirror_parents[0] if mirror_parents else None
    short = "after-" + ancestor[:7] if ancestor else "after-0000000"
    rendered, pairs = engine.transform_tree(
        ls_tree(SOURCE, commit),
        stamp_from(info["adate"]),
        info["author"],
        short,
        parent_text(mirror, ancestor),
    )
    message = tree_message(info["message"], pairs)
    tree = write_tree(mirror, rendered)
    cmd = ["commit-tree", tree]
    for parent in mirror_parents:
        cmd.extend(["-p", parent])
    env = os.environ.copy()
    env.update({
        "GIT_AUTHOR_NAME": info["author"],
        "GIT_AUTHOR_EMAIL": info["email"],
        "GIT_AUTHOR_DATE": info["adate"],
        "GIT_COMMITTER_NAME": info["committer"],
        "GIT_COMMITTER_EMAIL": info["cemail"],
        "GIT_COMMITTER_DATE": info["cdate"],
    })
    new = git(mirror, *cmd, env=env, input_bytes=message).stdout.strip().decode("ascii")
    mapping[commit] = new
    return new


def main() -> int:
    mirror = TARGET
    map_path = Path(os.environ.get("SPF_COMMIT_MAP", target_maps(mirror) / "commit-map"))
    refuse_write(mirror)
    if not mirror.exists() or not map_path.exists():
        raise SystemExit("the rewritten clone and commit map are required")
    mapping = load_map(map_path)
    head = git(mirror, "rev-parse", "master").stdout.strip().decode("ascii")
    reverse = {new: old for old, new in mapping.items() if new != ZERO}
    if head not in reverse:
        raise SystemExit("mirror master is not a commit in the map")
    cursor = reverse[head]
    pending = source_git("rev-list", "--reverse", f"{cursor}..master").splitlines()
    if not pending:
        print("no commits to import")
        return 0
    lists = Lists()
    tip = source_git("ls-tree", "-r", "--name-only", "master").decode("utf-8", "surrogateescape").splitlines()
    lists.set_tip_archives(tip)
    cache = {}

    def read_blob(oid: BlobId) -> BlobBytes:
        if oid not in cache:
            cache[oid] = subprocess.check_output(["git", "-C", str(SOURCE), "cat-file", "-p", oid])
        return cache[oid]

    engine = Engine(lists, read_blob=read_blob)
    limit = int(os.environ.get("SPF_IMPORT_LIMIT", "0"))
    done = 0
    for raw in pending:
        commit = raw.decode("ascii")
        try:
            new = import_commit(engine, mirror, commit, mapping)
        except Stop as exc:
            (target_maps(mirror) / "import-stop.txt").write_text(f"{commit} {exc}\n", encoding="utf-8")
            raise SystemExit(f"stopped at {commit}: {exc}") from exc
        git(mirror, "update-ref", "refs/heads/master", new)
        done += 1
        print(f"imported {commit} -> {new}")
        if limit and done >= limit:
            break
    lines = [f"{old} {new}" for old, new in mapping.items()]
    map_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"imported {done}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
