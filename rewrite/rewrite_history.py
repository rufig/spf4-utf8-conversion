"""Rewrite master of a fresh clone. The source repository is never modified.

The rewritten clone defaults to /tmp/spf4-utf8. Scratch files default to
/tmp/spf4-utf8.test. git-filter-repo writes to --target, so this script
passes the fresh clone as both --source and --target, and refuses a target
whose Git directory is this repository.
"""

import hashlib
import io
import json
import subprocess
import sys
import urllib.request
import zipfile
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
    BlobBytes, BlobId, CommitId, ContentId, DropMap, DropTarget, Entries, MapText,
    Mark, ParentFiles, Rendered, ShortHash, TreeMeta,
)
from spf_rewrite.rules import Lists, Stop
from spf_rewrite.sourceguard import SOURCE, TARGET, TEST_DIR, refuse_write, target_maps
from spf_rewrite.transform import Engine, stamp_from, tree_message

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


def clone_for_rewrite(dest: Path) -> None:
    refuse_write(dest)
    if dest.exists():
        raise SystemExit(f"refusing to reuse {dest}; remove it and run again")
    subprocess.run(
        ["git", "clone", "--no-local", str(SOURCE), str(dest)],
        check=True,
    )
    if absolute_git_dir(dest) == absolute_git_dir(ROOT):
        raise SystemExit(f"refusing to rewrite {ROOT}")
    heads = git(dest, "for-each-ref", "--format=%(refname)", "refs/heads").stdout.splitlines()
    for ref in heads:
        if ref != b"refs/heads/master":
            git(dest, "update-ref", "-d", ref.decode())
    tags = git(dest, "for-each-ref", "--format=%(objectname) %(refname)", "refs/tags").stdout.splitlines()
    for line in tags:
        oid, ref = line.split(b" ", 1)
        ancestor = git(dest, "merge-base", "--is-ancestor", oid, "master", check=False)
        if ancestor.returncode != 0:
            git(dest, "update-ref", "-d", ref.decode())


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


def content_id(data: BlobBytes) -> ContentId:
    return hashlib.sha1(data).hexdigest()


def _text_map(rendered: Rendered) -> ParentFiles:
    """Rewritten text of one commit, for RCS values reused by its children."""
    files = {}
    for path, (data, mode) in rendered.items():
        if mode.startswith("120"):
            continue
        try:
            files[path] = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
    return files


def load_meta(path: Path) -> TreeMeta:
    if not path.exists():
        return {}
    meta = {}
    for line in path.read_text(encoding="utf-8", errors="surrogateescape").splitlines():
        mode, sha, name = line.split(" ", 2)
        meta[name] = (mode, sha)
    return meta


def save_meta(path: Path, meta: TreeMeta) -> None:
    lines = [f"{mode} {sha} {name}" for name, (mode, sha) in sorted(meta.items())]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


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


def main() -> None:
    dest = TARGET
    clone_for_rewrite(dest)
    lists = Lists()
    tip = subprocess.check_output(
        ["git", "-C", str(dest), "ls-tree", "-r", "--name-only", "master"],
    ).decode("utf-8", "surrogateescape").splitlines()
    lists.set_tip_archives(tip)
    blob_cache = {}

    def read_blob(oid: BlobId) -> BlobBytes:
        if oid not in blob_cache:
            blob_cache[oid] = subprocess.check_output(["git", "-C", str(dest), "cat-file", "-p", oid])
        return blob_cache[oid]

    engine = Engine(lists, read_blob=read_blob)
    maps = target_maps(dest)
    trees = TEST_DIR / "trees"
    maps.mkdir(parents=True, exist_ok=True)
    trees.mkdir(parents=True, exist_ok=True)
    hash_by_mark = {}
    drops = {}
    marks = {}
    holder = {}
    texts = {}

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

    def parent_short(ancestor: DropTarget | None) -> ShortHash:
        if ancestor is None:
            return "after-0000000"
        renamed = holder["filter"]._get_rename(ancestor.encode("ascii"))
        if not renamed:
            return "after-0000000"
        return "after-" + renamed[:7].decode("ascii")

    def mark_for(data: BlobBytes) -> Mark:
        sha = content_id(data)
        if sha not in marks:
            blob = fr.Blob(data)
            holder["filter"].insert(blob)
            marks[sha] = blob.id
        return marks[sha]

    def callback(commit: Any, metadata: dict[str, Any]) -> None:
        old = commit.original_id.decode("ascii")
        if isinstance(commit.old_id, int):
            hash_by_mark[commit.old_id] = old
        try:
            ancestor, nparents = ancestor_of(metadata)
            rendered, pairs = engine.transform_tree(
                ls_tree(dest, old),
                stamp_from(commit.author_date),
                commit.author_name.decode("utf-8", "surrogateescape"),
                parent_short(ancestor),
                texts.get(ancestor, {}) if ancestor else {},
            )
            message = tree_message(commit.message, pairs)
        except Stop as exc:
            (maps / "rewrite-stop.txt").write_text(f"{old} {exc}\n", encoding="utf-8")
            raise SystemExit(f"stopped at {old}: {exc}") from exc
        meta = {path: (mode, content_id(data)) for path, (data, mode) in rendered.items()}
        parent_meta = load_meta(trees / ancestor) if ancestor else {}
        if nparents < 2 and meta == parent_meta:
            drops[old] = ancestor or ""
            commit.file_changes = []
            return
        changes = []
        for path, (data, mode) in rendered.items():
            if parent_meta.get(path) != meta[path]:
                changes.append(fr.FileChange(
                    b"M",
                    path.encode("utf-8", "surrogateescape"),
                    mark_for(data),
                    mode.encode("ascii"),
                ))
        for path in parent_meta:
            if path not in meta:
                changes.append(fr.FileChange(b"D", path.encode("utf-8", "surrogateescape")))
        commit.file_changes = changes
        commit.message = message
        commit.encoding = None
        save_meta(trees / old, meta)
        texts[old] = _text_map(rendered)

    args = fr.FilteringOptions.parse_args([
        "--source", str(dest),
        "--target", str(dest),
        "--force",
        "--quiet",
        "--prune-empty=always",
        "--preserve-commit-hashes",
    ])
    filt = fr.RepoFilter(args, commit_callback=callback)
    holder["filter"] = filt
    filt.run()
    text = (Path(dest) / ".git" / "filter-repo" / "commit-map").read_text(encoding="utf-8", errors="surrogateescape")
    (maps / "commit-map").write_text(rewrite_map(text, drops), encoding="utf-8")
    (maps / "drops.txt").write_text(
        "\n".join(f"{old} {parent}" for old, parent in drops.items()) + ("\n" if drops else ""),
        encoding="utf-8",
    )
    print(f"rewrote {dest}")


if __name__ == "__main__":
    main()
