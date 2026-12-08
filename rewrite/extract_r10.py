"""Extract the commits that touch the files named in the R10 checks.

The result is a new repository. The source repository is never modified.
git-filter-repo is given both --source and --target, and both are the
fresh clone.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rewrite"))

import rewrite_history
from spf_rewrite.roles import OrigPath
from spf_rewrite.sourceguard import SOURCE, TEST_DIR, refuse_write

fr = rewrite_history.fr

EXTRACT_ORIG = Path(os.environ.get("SPF_EXTRACT_ORIG", "/tmp/spf4-extraction.orig"))

# Case-insensitive path filters. A directory line keeps every file under it.
# src/spf.f holds the quoted src\win\spf_win_io.f operand, and src/spf_stub.f
# holds the quoted lib\EXT\SPF-ASM.F operand. Those two bullets name the
# operands, so the files that contain them are part of the selection.
R10_PATHS = (
    r"regex:(?i)^src/spf_module\.f$",
    r"regex:(?i)^devel/~mlg/ScatColn/ScatteredColonDef\.html$",
    r"regex:(?i)(^|/)bregexp_dll\.htm$",
    r"regex:(?i)(^|/)bregexp\.h$",
    r"regex:(?i)(^|/)forthguid\.txt$",
    r"regex:(?i)(^|/)forthguid\.bin$",
    r"regex:(?i)^devel/~ygrek/lib/linux/readline\.f$",
    r"regex:(?i)(^|/)conv\.f$",
    r"regex:(?i)(^|/)mime-decode\.f$",
    r"regex:(?i)^devel/~pinka/lib/lowercase\.f$",
    r"regex:(?i)(^|/)uppercase\.f$",
    r"regex:(?i)(^|/)urimap-rules\.f\.xml$",
    r"regex:(?i)^src/win/spf_win_io\.f$",
    r"regex:(?i)^src/spf\.f$",
    r"regex:(?i)^src/spf_stub\.f$",
    r"regex:(?i)(^|/)str2\.f$",
    r"regex:(?i)(^|/)psocket\.f$",
    r"regex:(?i)(^|/)spf-asm\.f$",
    r"regex:(?i)^lib/asm/readme\.txt$",
    r"regex:(?i)(^|/)author\.txt$",
    r"regex:(?i)^docs/hacking\.txt$",
    r"regex:(?i)^lib/spf\.err$",
    r"regex:(?i)^lib/spf\.eng\.err$",
    r"regex:(?i)^tools/debian/readme\.debian$",
    r"regex:(?i)^devel/~micro/sheduler/distrib/in\.log$",
    r"regex:(?i)^devel/~moleg/samples/2007-11-30/att\.zip$",
    r"regex:(?i)^devel/~yz/prog/xmenu/xmenu-add\.rar$",
    r"regex:(?i)^devel/~yz/prog/xmenu/mouse\.ico$",
    r"regex:(?i)^devel/~mak/openfirmware(/|$)",
    r"regex:(?i)^devel/~pinka/samples/2007/httpd/responsea(/|$)",
    r"regex:(?i)^devel/~mak/(lib/)?win32for/src/486asm\.f$",
    r"regex:(?i)(^|/)cop-93(/|$)",
    r"regex:(?i)(^|/)fsl(/|$)",
    r"regex:(?i)(^|/)cfasm(/|$)",
    r"regex:(?i)^devel/~micro/calc/calc1$",
    r"regex:(?i)^lib/asm/copyasm\.486$",
    r"regex:(?i)^lib/asm/support\.486$",
    r"regex:(?i)^lib/asm/486asm\.doc$",
    "glob:*.exe.manifest",
    r"regex:(?i)^src/spf_xmlhelp\.f$",
    r"regex:(?i)^src/spf_error_decoding\.f$",
    r"regex:(?i)^devel/~ygrek/doc/docbook(/|$)",
    r"regex:(?i)^devel/~ygrek/prog/fhlp(/|$)",
    r"regex:(?i)^devel/~micro/catalog/1\.f$",
    r"regex:(?i)^tools/doc/parts/html_header_1$",
    r"regex:(?i)^devel/~ygrek/lib/neilbawd/toolbelt\.f$",
    r"regex:(?i)^devel/~ygrek/lib/fun/kkv\.f$",
    r"regex:(?i)^lib/envir\.spf$",
    r"regex:(?i)^src/win/spf_win_envir\.f$",
    r"regex:(?i)^src/spf_envir\.f$",
)


def _compiled_patterns() -> tuple[list[re.Pattern[bytes]], list[str]]:
    compiled = []
    globs = []
    for line in R10_PATHS:
        if line.startswith("regex:"):
            compiled.append(re.compile(line[len("regex:"):].encode("ascii")))
        elif line.startswith("glob:"):
            globs.append(line[len("glob:"):])
        else:
            raise SystemExit(f"unsupported path filter {line}")
    return compiled, globs


def path_selected(path: OrigPath) -> bool:
    """True when this source path is one of the R10 files."""
    compiled, globs = _compiled_patterns()
    raw = path.encode("utf-8", "surrogateescape")
    if any(pattern.search(raw) for pattern in compiled):
        return True
    from fnmatch import fnmatch
    return any(fnmatch(path, pattern) for pattern in globs)


def extract_r10(dest: Path = EXTRACT_ORIG) -> Path:
    """Clone master and keep only commits that change an R10 file."""
    dest = Path(dest)
    refuse_write(dest)
    if dest.exists():
        raise SystemExit(f"refusing to reuse {dest}; remove it and run again")
    if rewrite_history.absolute_git_dir(SOURCE) == rewrite_history.absolute_git_dir(ROOT):
        raise SystemExit(f"refusing to read and write {ROOT}")
    subprocess.run(
        ["git", "clone", "--no-local", "--branch", "master", "--single-branch", str(SOURCE), str(dest)],
        check=True,
    )
    if rewrite_history.absolute_git_dir(dest) == rewrite_history.absolute_git_dir(ROOT):
        raise SystemExit(f"refusing to rewrite {ROOT}")
    tags = subprocess.check_output(
        ["git", "-C", str(dest), "for-each-ref", "--format=%(objectname) %(refname)", "refs/tags"],
    ).splitlines()
    for line in tags:
        oid, ref = line.split(b" ", 1)
        ancestor = subprocess.run(
            ["git", "-C", str(dest), "merge-base", "--is-ancestor", oid, "master"],
            capture_output=True,
        )
        if ancestor.returncode != 0:
            subprocess.run(
                ["git", "-C", str(dest), "update-ref", "-d", ref.decode()],
                check=True,
            )
    paths = TEST_DIR / "r10-paths.txt"
    paths.parent.mkdir(parents=True, exist_ok=True)
    paths.write_text("\n".join(R10_PATHS) + "\n", encoding="ascii")
    args = fr.FilteringOptions.parse_args([
        "--source", str(dest),
        "--target", str(dest),
        "--force",
        "--quiet",
        "--prune-empty=always",
        "--paths-from-file", str(paths),
    ])
    fr.RepoFilter(args).run()
    subprocess.run(["git", "-C", str(dest), "remote", "remove", "origin"], check=False)
    commits = subprocess.check_output(
        ["git", "-C", str(dest), "rev-list", "--count", "master"], text=True,
    ).strip()
    files = subprocess.check_output(
        ["git", "-C", str(dest), "ls-tree", "-r", "--name-only", "master"], text=True,
    ).splitlines()
    print(f"extracted {dest}: {commits} commits, {len(files)} files at master")
    return dest


def main() -> int:
    extract_r10()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
