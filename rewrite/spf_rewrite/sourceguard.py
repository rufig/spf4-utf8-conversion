"""The source clone is read-only. Every write refuses that path."""

import os
import shlex
import subprocess
import sys
from pathlib import Path

SOURCE = Path(os.environ.get("SPF_SOURCE", "/work/forth.data/repo/rufig/spf")).resolve()

# /tmp is tmpfs. The rewritten mirror and the test scratch live there.
TARGET = Path(os.environ.get("SPF_REWRITE_DEST", "/tmp/spf4-utf8"))
TEST_DIR = Path(os.environ.get("SPF_TEST_DIR", "/tmp/spf4-utf8.test"))


def target_maps(dest: Path | str | None = None) -> Path:
    """Commit maps for one rewritten clone, in a sibling directory.

    Anchor the clone path first. The string "." plus the ".maps" suffix is
    "..maps", so a dest of "." or "./" would miss the sibling of the cwd.
    """
    root = Path(dest) if dest is not None else TARGET
    root = Path(os.path.abspath(root))
    return root.parent / (root.name + ".maps")

READ_ONLY_GIT = {
    "cat-file", "ls-tree", "rev-list", "rev-parse", "log", "show",
    "for-each-ref", "merge-base", "diff", "diff-tree", "status",
    "name-rev", "config", "symbolic-ref",
}


def refuse_write(path: Path | str) -> None:
    target = Path(path).resolve()
    if target == SOURCE or SOURCE in target.parents or target in SOURCE.parents:
        raise SystemExit(f"refusing to modify the source repository {SOURCE}")


def git_read(repo: Path, *args: str) -> list[str]:
    if args and args[0] not in READ_ONLY_GIT:
        raise SystemExit(f"refusing git command {args[0]!r} on a read helper")
    repo = Path(repo).resolve()
    if repo == SOURCE and args and args[0] not in READ_ONLY_GIT:
        raise SystemExit(f"refusing to modify the source repository {SOURCE}")
    return ["git", "-C", str(repo), *args]


def _git_argv(args: object) -> list[str] | None:
    if isinstance(args, (str, bytes)) or args is None:
        return None
    try:
        argv = [os.fsdecode(part) if isinstance(part, bytes) else str(part) for part in args]  # type: ignore[union-attr]
    except TypeError:
        return None
    if not argv or Path(argv[0]).name != "git":
        return None
    return argv


def enable_git_trace() -> None:
    """Print each git command before it starts. Later calls leave the hook in place."""
    if getattr(subprocess.Popen, "_spf_git_trace", False):
        return
    original = subprocess.Popen

    def popen(args, *pargs, **kwargs):  # type: ignore[no-untyped-def]
        argv = _git_argv(args)
        if argv is not None:
            print(" ".join(shlex.quote(part) for part in argv), file=sys.stderr, flush=True)
        return original(args, *pargs, **kwargs)

    popen._spf_git_trace = True  # type: ignore[attr-defined]
    subprocess.Popen = popen  # type: ignore[assignment]
