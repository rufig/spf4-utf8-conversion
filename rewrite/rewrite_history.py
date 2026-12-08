"""Rewrite master of a fresh clone. The source repository is never modified.

The rewritten clone defaults to /tmp/spf4-utf8. git-filter-repo writes to --target, so this script
passes the fresh clone as both --source and --target, and refuses a target
whose Git directory is this repository.
"""

import argparse
import io
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rewrite"))

# Same pin as pyproject.toml. Used only when the installed module is absent.
FILTER_REPO_VERSION = "2.47.0"
LOCAL_FILTER_REPO = ROOT / "rewrite" / "third_party" / "git_filter_repo.py"


def download_filter_repo(dest: Path) -> None:
    meta_url = f"https://pypi.org/pypi/git-filter-repo/{FILTER_REPO_VERSION}/json"
    with urllib.request.urlopen(meta_url, timeout=60) as response:
        meta = json.load(response)
    wheel_url = next(
        item["url"] for item in meta["urls"] if item["packagetype"] == "bdist_wheel"
    )
    with urllib.request.urlopen(wheel_url, timeout=60) as response:
        payload = response.read()
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        data = archive.read("git_filter_repo.py")
    dest.parent.mkdir(parents=True, exist_ok=True)
    temporary = dest.with_suffix(".py.part")
    temporary.write_bytes(data)
    temporary.replace(dest)


def load_git_filter_repo() -> Any:
    try:
        import git_filter_repo
        return git_filter_repo
    except ImportError:
        pass
    if not LOCAL_FILTER_REPO.is_file():
        download_filter_repo(LOCAL_FILTER_REPO)
    sys.path.insert(0, str(LOCAL_FILTER_REPO.parent))
    import git_filter_repo
    return git_filter_repo


fr = load_git_filter_repo()

from spf_rewrite.roles import (
    BlobBytes, BlobId, CommitId, DropMap, DropTarget, MapText, Mark, Mode, NewPath,
    OrigPath, SourceFiles, TreeMeta,
)
from spf_rewrite.rules import (
    Lists, Stop, collect_ever_added, ever_added_file, parse_added_log, write_ever_added,
)
from spf_rewrite.sourceguard import SOURCE, TARGET, enable_git_trace, refuse_write, target_maps
from spf_rewrite.transform import Engine, content_id, stale_paths, stamp_from, tree_message

ZERO: CommitId = "0" * 40


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    refuse_write(repo)
    proc = subprocess.run(["git", "-C", str(repo), *args], check=False, capture_output=True)
    if check and proc.returncode != 0:
        raise SystemExit(proc.stderr.decode("utf-8", "replace"))
    return proc


def absolute_git_dir(path: Path) -> Path:
    proc = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--absolute-git-dir"],
        check=True, capture_output=True, text=True,
    )
    return Path(proc.stdout.strip()).resolve()


def clone_master(dest: Path) -> None:
    """Clone master into dest. A non-empty dest keeps its files; only .git is added."""
    command = [
        "git", "clone", "--no-local", "--branch", "master", "--single-branch",
        str(SOURCE),
    ]
    if not dest.exists() or not any(dest.iterdir()):
        subprocess.run([*command, str(dest)], check=True)
        return
    staging = Path(tempfile.mkdtemp(prefix=f".{dest.name}.clone.", dir=dest.parent))
    try:
        subprocess.run([*command, str(staging)], check=True)
        shutil.move(str(staging / ".git"), str(dest / ".git"))
    finally:
        shutil.rmtree(staging)


def refuse_this_repo(dest: Path) -> None:
    if absolute_git_dir(dest) == absolute_git_dir(ROOT):
        raise SystemExit(f"refusing to rewrite {ROOT}")


def backup_name(dest: Path, tip: str) -> str:
    """``backup.YYYY-MM-DD.hhhhhhh`` from the tip's UTC committer date."""
    stamp = int(git(dest, "log", "-1", "--format=%ct", tip).stdout.decode().strip())
    date = datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d")
    return f"backup.{date}.{tip[:7]}"


def park_master(dest: Path) -> str:
    """Rename master to a backup branch and leave HEAD on that branch."""
    tip = git(dest, "rev-parse", "master").stdout.decode().strip()
    name = backup_name(dest, tip)
    existing = git(dest, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}", check=False)
    if existing.returncode == 0:
        raise SystemExit(f"backup branch {name} already exists")
    git(dest, "branch", "-m", "master", name)
    print(f"saved master as {name}")
    return name


def fetch_source_master(dest: Path) -> None:
    """Point master at source master. Source tags that are fetched are pruned later."""
    git(dest, "fetch", "--no-tags", str(SOURCE), "+refs/heads/master:refs/heads/master")
    has_tags = subprocess.run(
        ["git", "-C", str(SOURCE), "for-each-ref", "--format=%(refname)", "refs/tags"],
        check=True, capture_output=True,
    )
    if has_tags.stdout.strip():
        git(dest, "fetch", str(SOURCE), "+refs/tags/*:refs/tags/*")
    git(dest, "symbolic-ref", "HEAD", "refs/heads/master")


def clear_filter_repo_continuation(dest: Path) -> None:
    """A new rewrite must not continue the previous filter-repo metadata."""
    marker = absolute_git_dir(dest) / "filter-repo" / "already_ran"
    if marker.is_file():
        marker.unlink()


def prune_refs(dest: Path) -> None:
    heads = git(dest, "for-each-ref", "--format=%(refname)", "refs/heads").stdout.splitlines()
    for ref in heads:
        name = ref.decode()
        if name == "refs/heads/master" or name.startswith("refs/heads/backup."):
            continue
        git(dest, "update-ref", "-d", name)
    tags = git(dest, "for-each-ref", "--format=%(objectname) %(refname)", "refs/tags").stdout.splitlines()
    for line in tags:
        oid, ref = line.split(b" ", 1)
        ancestor = git(dest, "merge-base", "--is-ancestor", oid, "master", check=False)
        if ancestor.returncode != 0:
            git(dest, "update-ref", "-d", ref.decode())


def refs_to_rewrite(dest: Path) -> list[str]:
    """Refs git-filter-repo may move. Backup branches stay at their current commits."""
    refs = ["refs/heads/master"]
    tags = git(dest, "for-each-ref", "--format=%(refname)", "refs/tags").stdout.splitlines()
    refs.extend(ref.decode() for ref in tags)
    return refs


def clone_for_rewrite(dest: Path, force: bool = False) -> list[str]:
    """Prepare dest. Return refs to pass to git-filter-repo, or none for its default."""
    refuse_write(dest)
    limit: list[str] = []
    if (dest / ".git").exists():
        if not force:
            raise SystemExit(f"refusing to reuse {dest}; remove it or pass --force")
        refuse_this_repo(dest)
        park_master(dest)
        fetch_source_master(dest)
        clear_filter_repo_continuation(dest)
        prune_refs(dest)
        limit = refs_to_rewrite(dest)
    else:
        if dest.exists() and not force:
            raise SystemExit(f"refusing to reuse {dest}; remove it or pass --force")
        clone_master(dest)
        refuse_this_repo(dest)
        prune_refs(dest)
    return limit


def resolve_drop(old: CommitId, drops: DropMap) -> DropTarget:
    seen = set()
    while old in drops and old not in seen:
        seen.add(old)
        old = drops[old]
    return old


def rewrite_map(text: MapText, drops: DropMap) -> MapText:
    mapping = {}
    order = []
    for line in text.splitlines():
        if not line.strip():
            continue
        old, new = line.split()
        if len(old) != 40 or len(new) != 40:
            continue
        mapping[old] = new
        order.append(old)

    def kept(old: CommitId, seen: set[CommitId] | None = None) -> CommitId:
        seen = seen or set()
        if old in seen:
            return ZERO
        seen.add(old)
        if old in drops:
            return kept(drops[old], seen)
        return mapping.get(old, ZERO)

    lines = []
    for old in order:
        new = mapping[old]
        if new == ZERO or old in drops:
            new = kept(old)
        lines.append(f"{old} {new}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Rewrite master of a fresh clone.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="if the target has .git, rename master to backup.YYYY-MM-DD.hhhhhhh and rewrite a new master in that repository",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="print each git command before it runs, and a timestamped count of commits, dropped commits, tree files, and blobs after every 500 commits",
    )
    args = parser.parse_args(argv)
    verbose = args.verbose
    if verbose:
        enable_git_trace()
    dest = TARGET
    limit_refs = clone_for_rewrite(dest, force=args.force)
    lists = Lists()
    tip = subprocess.check_output(
        ["git", "-C", str(dest), "ls-tree", "-r", "--name-only", "master"],
    ).decode("utf-8", "surrogateescape").splitlines()
    lists.set_tip_archives(tip)
    added = git(dest, "log", "master", "--raw", "--diff-filter=A", "--format=", "--no-abbrev", "-z")
    try:
        ever_added = collect_ever_added(lists, parse_added_log(added.stdout))
    except Stop as exc:
        raise SystemExit(f"stopped while listing added paths: {exc}") from exc
    added_file = ever_added_file(absolute_git_dir(dest))
    write_ever_added(added_file, ever_added)
    lists.set_ever_added(ever_added)
    saved_blobs: dict[BlobId | int, BlobBytes] = {}
    mark_to_oid: dict[int, BlobId] = {}
    seen_blobs = 0
    seen_commits = 0

    def save_blob(blob: Any, _metadata: dict[str, Any]) -> None:
        # Blobs inserted for the rewritten text have no original id.
        nonlocal seen_blobs
        original = blob.original_id
        if not original:
            return
        if isinstance(original, bytes):
            original = original.decode("ascii")
        saved_blobs[original] = blob.data
        saved_blobs[blob.id] = blob.data
        mark_to_oid[blob.id] = original
        seen_blobs += 1

    def note_commit(files: int) -> None:
        nonlocal seen_commits
        seen_commits += 1
        if verbose and seen_commits % 500 == 0:
            stamp = datetime.now().astimezone().isoformat(sep=" ", timespec="seconds")
            print(
                f"{stamp} commits {seen_commits} dropped {len(drops)} files {files} blobs {seen_blobs}",
                file=sys.stderr,
                flush=True,
            )

    def read_blob(oid: BlobId) -> BlobBytes:
        try:
            return saved_blobs[oid]
        except KeyError:
            raise Stop(f"blob {oid} was not saved") from None

    engine = Engine(lists, read_blob=read_blob)
    maps = target_maps(dest)
    maps.mkdir(parents=True, exist_ok=True)
    hash_by_mark = {}
    drops = {}
    marks = {}
    holder = {}
    meta_at: dict[CommitId, TreeMeta] = {}
    source_at: dict[CommitId, SourceFiles] = {}
    owner_at: dict[CommitId, dict[NewPath, OrigPath]] = {}
    texts = {}
    stale_at: dict[CommitId, set[OrigPath]] = {}
    read_stats: list[tuple[str, int, int]] = []

    def ancestor_of(metadata: dict[str, Any]) -> tuple[DropTarget | None, int]:
        parents = metadata.get("orig_parents") or []
        if not parents:
            return None, 0
        first = parents[0]
        if isinstance(first, int):
            parent = hash_by_mark.get(first)
        else:
            parent = first
        if parent is None:
            raise Stop("parent commit was not seen before its child")
        if isinstance(parent, bytes):
            parent = parent.decode("ascii")
        return resolve_drop(parent, drops), len(parents)

    def mark_for(data: BlobBytes) -> Mark:
        sha = content_id(data)
        if sha not in marks:
            blob = fr.Blob(data)
            holder["filter"].insert(blob)
            marks[sha] = blob.id
        return marks[sha]

    def source_parent(metadata: dict[str, Any]) -> CommitId | None:
        parents = metadata.get("orig_parents") or []
        if not parents:
            return None
        first = parents[0]
        if isinstance(first, int):
            parent = hash_by_mark.get(first)
        else:
            parent = first
        if parent is None:
            raise Stop("parent commit was not seen before its child")
        if isinstance(parent, bytes):
            parent = parent.decode("ascii")
        return parent

    def file_delta(commit: Any) -> list[tuple[str, OrigPath, BlobId | None, Mode | None]]:
        delta = []
        for change in commit.file_changes:
            kind = change.type.decode("ascii") if isinstance(change.type, bytes) else change.type
            name = change.filename.decode("utf-8", "surrogateescape")
            if kind == "D":
                delta.append(("D", name, None, None))
                continue
            blob = change.blob_id
            if isinstance(blob, int):
                try:
                    blob = mark_to_oid[blob]
                except KeyError:
                    raise Stop(f"blob mark for {name} has no source id") from None
            elif isinstance(blob, bytes):
                blob = blob.decode("ascii")
            mode = change.mode.decode("ascii") if isinstance(change.mode, bytes) else change.mode
            delta.append(("M", name, blob, mode))
        return delta

    def callback(commit: Any, metadata: dict[str, Any]) -> None:
        old = commit.original_id.decode("ascii")
        if isinstance(commit.old_id, int):
            hash_by_mark[commit.old_id] = old
        try:
            ancestor, nparents = ancestor_of(metadata)
            immediate = source_parent(metadata)
            parent_meta = meta_at.get(ancestor, {}) if ancestor else {}
            parent_owner = owner_at.get(ancestor, {}) if ancestor else {}
            inherited = stale_at.get(immediate, set()) if immediate and immediate != ancestor else set()
            changes = file_delta(commit)
            delta = engine.apply_delta(
                changes,
                source_at.get(immediate, {}) if immediate else {},
                parent_meta,
                parent_owner,
                texts.get(ancestor, {}) if ancestor else {},
                stamp_from(commit.author_date),
                commit.author_name.decode("utf-8", "surrogateescape"),
                "since-" + old[:7],
                inherited,
            )
            message = tree_message(commit.message, lists)
        except Stop as exc:
            (maps / "rewrite-stop.txt").write_text(f"{old} {exc}\n", encoding="utf-8")
            raise SystemExit(f"stopped at {old}: {exc}") from exc
        source_at[old] = delta.source
        comparable = {path: (mode, sha) for path, (mode, sha, _origin) in delta.meta.items()}
        parent_comparable = {path: (mode, sha) for path, (mode, sha, _origin) in parent_meta.items()}
        role = "root" if ancestor is None else "commit"
        read_stats.append((role, len(engine.blob_reads), len(engine.planned_sources)))
        if nparents < 2 and comparable == parent_comparable:
            seeds = set(inherited)
            for kind, path, _blob, _mode in changes:
                if kind != "D":
                    seeds.add(path)
            stale_at[old] = stale_paths(delta.source, parent_owner, parent_meta, seeds)
            drops[old] = ancestor or ""
            commit.file_changes = []
            note_commit(len(delta.source))
            return
        meta_at[old] = delta.meta
        owner_at[old] = delta.owner
        texts[old] = delta.texts
        changes = []
        for path, (data, mode) in delta.rendered.items():
            changes.append(fr.FileChange(
                b"M",
                path.encode("utf-8", "surrogateescape"),
                mark_for(data),
                mode.encode("ascii"),
            ))
        for path in delta.deleted:
            changes.append(fr.FileChange(b"D", path.encode("utf-8", "surrogateescape")))
        commit.file_changes = changes
        commit.message = message
        commit.encoding = None
        note_commit(len(delta.source))

    filter_argv = [
        "--source", str(dest),
        "--target", str(dest),
        "--force",
        "--quiet",
        "--prune-empty=always",
        "--preserve-commit-hashes",
    ]
    if limit_refs:
        # --refs keeps backup.* where it is. git-filter-repo --force then
        # writes the rewritten master into this repository.
        filter_argv.extend(["--refs", *limit_refs])
    args = fr.FilteringOptions.parse_args(filter_argv)
    filt = fr.RepoFilter(args, blob_callback=save_blob, commit_callback=callback)
    holder["filter"] = filt
    filt.run()
    if not added_file.is_file():
        write_ever_added(added_file, ever_added)
    singles = [reads for role, reads, planned in read_stats if planned == 1 and reads > 0]
    root = [(reads, planned) for role, reads, planned in read_stats if role == "root"]
    problems = []
    if not root or root[0][0] < 1 or root[0][0] != root[0][1]:
        problems.append("root commit did not read every surviving file")
    if not singles:
        problems.append("no one-file commit was rendered")
    if any(reads != 1 for reads in singles):
        problems.append("a one-file commit read more than that file")
    if any(reads > planned for _role, reads, planned in read_stats):
        problems.append("a commit read a blob it did not transform")
    (maps / "blob-reads.txt").write_text(
        "\n".join([
            f"root {root[0][0] if root else 0}",
            f"single {len(singles)}",
            f"single_max {max(singles) if singles else 0}",
            f"dropped {len(drops)}",
            *problems,
        ]) + "\n",
        encoding="utf-8",
    )
    text = (Path(dest) / ".git" / "filter-repo" / "commit-map").read_text(encoding="utf-8", errors="surrogateescape")
    (maps / "commit-map").write_text(rewrite_map(text, drops), encoding="utf-8")
    (maps / "drops.txt").write_text(
        "\n".join(f"{old} {parent}" for old, parent in drops.items()) + ("\n" if drops else ""),
        encoding="utf-8",
    )
    print(f"rewrote {dest}")
    print(f"dropped {len(drops)}")


if __name__ == "__main__":
    main()
