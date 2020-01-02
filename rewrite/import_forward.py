"""Import source commits that are newer than the mapped mirror tip.

The source repository is never modified. Each imported commit is the whole
transformed tree, written with git commit-tree.
"""

import argparse
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import TypedDict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rewrite"))

from spf_rewrite.roles import (
    AuthorDate, AuthorName, BlobBytes, BlobId, CommitId, CommitMap, Entries,
    MessageBytes, Mode, NewPath, OrigPath, TreeId, TreeMeta,
)
from spf_rewrite.rules import Lists, Stop, ever_added_file, read_ever_added
from spf_rewrite.sourceguard import SOURCE, TARGET, enable_git_trace, git_read, refuse_write, target_maps
from spf_rewrite.transform import Delta, Engine, stamp_from, tree_message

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


def source_for_mirror(mapping: CommitMap, mirror_commit: CommitId) -> CommitId | None:
    """Source id for a mirror commit. Later map lines replace an earlier alias.

    The mirror tip is not required to be the last line. Dropped source commits
    share the mirror id of the kept ancestor, and the last of those lines is
    the cursor.
    """
    found = None
    for old, new in mapping.items():
        if new == mirror_commit:
            found = old
    return found


def on_source_master(commit: CommitId) -> bool:
    proc = subprocess.run(
        git_read(SOURCE, "merge-base", "--is-ancestor", commit, "master"),
        capture_output=True,
    )
    return proc.returncode == 0


def converging_commit(
    history: list[CommitId],
    mapping: CommitMap,
    reachable: set[CommitId],
) -> tuple[CommitId, CommitId] | None:
    """Newest mirror commit that still maps to a source commit on source master.

    ``history`` is newest first. The cursor is the last map line for that
    mirror commit whose source id is reachable from source master.
    """
    chosen: dict[CommitId, CommitId] = {}
    for old, new in mapping.items():
        if new == ZERO or old not in reachable:
            continue
        chosen[new] = old
    for mirror_commit in history:
        cursor = chosen.get(mirror_commit)
        if cursor:
            return mirror_commit, cursor
    return None


def backup_name(mirror: Path, tip: CommitId) -> str:
    """``backup.YYYY-MM-DD.hhhhhhh`` from the tip's UTC committer date."""
    stamp = int(git(mirror, "log", "-1", "--format=%ct", tip).stdout.decode().strip())
    date = datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d")
    return f"backup.{date}.{tip[:7]}"


def park_diverged_master(mirror: Path, head: CommitId, reset_to: CommitId) -> str:
    """Save the diverged tip, then point master at the newest converging commit."""
    name = backup_name(mirror, head)
    existing = git(mirror, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}", check=False)
    if existing.returncode == 0:
        raise SystemExit(f"backup branch {name} already exists")
    git(mirror, "branch", name, head)
    checked = git(mirror, "symbolic-ref", "-q", "HEAD", check=False)
    if checked.returncode == 0 and checked.stdout.strip() == b"refs/heads/master":
        git(mirror, "read-tree", "--reset", "-u", reset_to)
    git(mirror, "update-ref", "refs/heads/master", reset_to)
    print(f"saved diverged master as {name}")
    print(f"reset master to {reset_to}")
    return name


def source_master_commits() -> set[CommitId]:
    return {line.decode("ascii") for line in source_git("rev-list", "master").splitlines()}


def recover_divergence(mirror: Path, mapping: CommitMap, head: CommitId) -> CommitId:
    history = [
        line.decode("ascii")
        for line in git(mirror, "rev-list", "--first-parent", "master").stdout.splitlines()
    ]
    found = converging_commit(history, mapping, source_master_commits())
    if found is None:
        raise SystemExit(
            "mirror master diverges from source master and no converging commit was found"
        )
    reset_to, cursor = found
    if reset_to != head:
        park_diverged_master(mirror, head, reset_to)
    return cursor


def require_clean(mirror: Path) -> None:
    """Stop when the index or work tree differs from the checked-out commit.

    Untracked files are left in place. No option overrides this stop.
    """
    for args in (("diff", "--cached", "--quiet"), ("diff", "--quiet")):
        proc = git(mirror, *args, check=False)
        if proc.returncode == 1:
            raise SystemExit("mirror work tree or index is dirty")
        if proc.returncode != 0:
            raise SystemExit(proc.stderr.decode("utf-8", "replace"))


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


def diff_changes(commit: CommitId, parent: CommitId | None) -> list[tuple[str, OrigPath, BlobId | None, Mode | None]]:
    """Source delta against the first parent. The root lists every file as an add."""
    if parent is None:
        return [("M", path, blob, mode) for path, (blob, mode) in ls_tree(SOURCE, commit).items()]
    raw = source_git("diff-tree", "-r", "-z", "--no-commit-id", parent, commit)
    items = raw.split(b"\0")
    changes = []
    index = 0
    while index < len(items):
        header = items[index]
        if not header:
            index += 1
            continue
        parts = header.split()
        newmode = parts[1].decode("ascii")
        newsha = parts[3].decode("ascii")
        status = parts[4].decode("ascii")
        index += 1
        path = items[index].decode("utf-8", "surrogateescape")
        index += 1
        if status[:1] in ("R", "C"):
            dest = items[index].decode("utf-8", "surrogateescape")
            index += 1
            changes.append(("D", path, None, None))
            changes.append(("M", dest, newsha, newmode))
            continue
        if status == "D":
            changes.append(("D", path, None, None))
        else:
            changes.append(("M", path, newsha, newmode))
    return changes


class MirrorTexts(dict[NewPath, str]):
    """Parent text loaded when a rewritten file asks for it."""

    def __init__(self, mirror: Path, ancestor: CommitId | None) -> None:
        super().__init__()
        self.mirror = mirror
        self.ancestor = ancestor

    def get(self, path: NewPath, default: str = "") -> str:  # type: ignore[override]
        if path in self:
            return super().get(path, default)
        if not self.ancestor:
            return default
        proc = git(self.mirror, "cat-file", "-p", f"{self.ancestor}:{path}", check=False)
        if proc.returncode != 0:
            self[path] = ""
            return default
        try:
            text = proc.stdout.decode("utf-8")
        except UnicodeDecodeError:
            text = ""
        self[path] = text
        return text or default


def advance_master(mirror: Path, new: CommitId) -> None:
    """Move master to the imported commit and fast-forward a master checkout.

    commit-tree writes the commit without touching the index. When master is
    checked out, read-tree -m -u brings the index and work tree forward from
    the previous tip, so files this commit changed are no longer the old blobs.
    """
    checked_out = git(mirror, "symbolic-ref", "-q", "HEAD", check=False)
    if checked_out.returncode == 0 and checked_out.stdout.strip() == b"refs/heads/master":
        old = git(mirror, "rev-parse", "HEAD").stdout.strip().decode("ascii")
        git(mirror, "read-tree", "-m", "-u", old, new)
    git(mirror, "update-ref", "refs/heads/master", new)


def write_delta(mirror: Path, ancestor: CommitId | None, delta: Delta) -> TreeId:
    """Copy the mirror parent, then apply this commit's rendered files and deletions."""
    index = tempfile.NamedTemporaryFile(prefix="spf-index-", delete=False)
    index.close()
    env = os.environ.copy()
    env["GIT_INDEX_FILE"] = index.name
    try:
        if ancestor:
            git(mirror, "read-tree", ancestor, env=env)
        else:
            git(mirror, "read-tree", "--empty", env=env)
        for path, (data, mode) in sorted(delta.rendered.items()):
            oid = git(mirror, "hash-object", "-w", "--stdin", input_bytes=data).stdout.strip().decode("ascii")
            git(mirror, "update-index", "--add", "--cacheinfo", f"{mode},{oid},{path}", env=env)
        for path in delta.deleted:
            git(mirror, "update-index", "--force-remove", "--", path, env=env, check=False)
        return git(mirror, "write-tree", env=env).stdout.strip().decode("ascii")
    finally:
        Path(index.name).unlink(missing_ok=True)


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
    source_parent = parents[0] if parents else None
    parent_source = ls_tree(SOURCE, source_parent) if source_parent else {}
    mirror_paths = ls_tree(mirror, ancestor) if ancestor else {}
    parent_meta: TreeMeta = {path: (mode, blob, "") for path, (blob, mode) in mirror_paths.items()}
    delta = engine.apply_delta(
        diff_changes(commit, source_parent),
        parent_source,
        parent_meta,
        {},
        MirrorTexts(mirror, ancestor),
        stamp_from(info["adate"]),
        info["author"],
        "since-" + commit[:7],
    )
    message = tree_message(info["message"], engine.lists)
    tree = write_delta(mirror, ancestor, delta)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import source commits newer than the mapped mirror tip.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="if mirror master diverges, back it up, reset to the newest converging commit, and import",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="print each git command before it runs",
    )
    args = parser.parse_args(argv)
    if args.verbose:
        enable_git_trace()
    mirror = TARGET
    map_path = Path(os.environ.get("SPF_COMMIT_MAP", target_maps(mirror) / "commit-map"))
    refuse_write(mirror)
    if not mirror.exists() or not map_path.exists():
        raise SystemExit("the rewritten clone and commit map are required")
    require_clean(mirror)
    mapping = load_map(map_path)
    head = git(mirror, "rev-parse", "master").stdout.strip().decode("ascii")
    cursor = source_for_mirror(mapping, head)
    if cursor is None:
        raise SystemExit("mirror master is not a commit in the map")
    if not on_source_master(cursor):
        if not args.force:
            raise SystemExit(
                f"source commit {cursor} mapped from mirror master is not on source master; "
                "the source repository was rewritten and diverges from the mirror"
            )
        cursor = recover_divergence(mirror, mapping, head)
    pending = source_git("rev-list", "--reverse", f"{cursor}..master").splitlines()
    if not pending:
        print("no commits to import")
        return 0
    lists = Lists()
    tip = source_git("ls-tree", "-r", "--name-only", "master").decode("utf-8", "surrogateescape").splitlines()
    lists.set_tip_archives(tip)
    added_file = ever_added_file(Path(git(mirror, "rev-parse", "--absolute-git-dir").stdout.decode().strip()))
    if not added_file.is_file():
        raise SystemExit(f"missing {added_file}")
    lists.set_ever_added(read_ever_added(added_file))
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
        advance_master(mirror, new)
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
