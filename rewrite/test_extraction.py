"""Convert the R10 extraction and roughly check the result.

The converted repository is left at /tmp/spf4-extraction.utf8 so its log
can be compared with /tmp/spf4-extraction.orig. A second run leaves that
target in place and only checks it. --force, when the target already has
.git, renames master to backup.YYYY-MM-DD.hhhhhhh and rewrites a new master
in that repository, leaving other files in place. --verbose prints each git command before it runs, and after every 500 commits prints a local timestamp and the number of processed commits, dropped commits, files in the source tree, and blobs.
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ORIG = Path(os.environ.get("SPF_EXTRACT_ORIG", "/tmp/spf4-extraction.orig"))
UTF8 = Path(os.environ.get("SPF_EXTRACT_UTF8", "/tmp/spf4-extraction.utf8"))
os.environ["SPF_SOURCE"] = str(ORIG)
os.environ["SPF_REWRITE_DEST"] = str(UTF8)
os.environ["SPF_TEST_DIR"] = os.environ.get("SPF_EXTRACT_TEST", "/tmp/spf4-extraction.test")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rewrite"))

from spf_rewrite.roles import BlobBytes, CommitId, CommitMap, OrigPath
from spf_rewrite.sourceguard import enable_git_trace, target_maps
from spf_rewrite.text import _is_binary_ext, _is_binary_magic

MAP = target_maps(UTF8) / "commit-map"
ZERO: CommitId = "0" * 40


def git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(repo), *args])


def orig_head() -> CommitId:
    return git(ORIG, "rev-parse", "master").decode().strip()


def convert(force: bool = False, verbose: bool = False) -> None:
    if UTF8.exists() and not force:
        raise SystemExit(f"{UTF8} already exists; pass --force to convert again")
    argv: list[str] = []
    if force:
        argv.append("--force")
    if verbose:
        argv.append("--verbose")
    before = orig_head()
    import rewrite_history
    rewrite_history.main(argv)
    after = orig_head()
    if after != before:
        raise SystemExit("the extraction repository was modified")


def load_map() -> CommitMap:
    mapping = {}
    for line in MAP.read_text(encoding="utf-8").splitlines():
        if line.strip():
            old, new = line.split()
            mapping[old] = new
    return mapping


def tip_names() -> list[OrigPath]:
    text = git(UTF8, "ls-tree", "-r", "--name-only", "master").decode("utf-8", "surrogateescape")
    return text.splitlines()


def blob(path: OrigPath) -> BlobBytes:
    return git(UTF8, "cat-file", "-p", f"master:{path}")


def _rcs_values(data: BlobBytes) -> list[str]:
    text = data.decode("utf-8")
    found = []
    for name in ("Date", "Revision", "Id"):
        found.extend(re.findall(rf"\${name}: [^\n$]*\$", text))
    return found


def check() -> list[str]:
    problems: list[str] = []

    def fail(message: str) -> None:
        problems.append(message)

    if not UTF8.exists():
        fail(f"missing {UTF8}")
        return problems
    utf8_count = int(git(UTF8, "rev-list", "--count", "master"))
    orig_count = int(git(ORIG, "rev-list", "--count", "master"))
    if utf8_count < 1 or utf8_count > orig_count:
        fail(f"commit count {utf8_count} is outside 1..{orig_count}")

    orig_ids = git(ORIG, "rev-list", "master").decode().splitlines()
    mapping = load_map()
    missing = [old for old in orig_ids if old not in mapping]
    if missing:
        fail(f"commit map misses {len(missing)} extraction commits")
    zeros = [old for old, new in mapping.items() if new == ZERO]
    if zeros:
        fail(f"commit map still has {len(zeros)} dropped commits")
    head = git(UTF8, "rev-parse", "master").decode().strip()
    if head not in mapping.values():
        fail("utf8 master is not a commit in the map")

    sample = orig_ids[len(orig_ids) // 2]
    mirrored = mapping.get(sample)
    if mirrored and mirrored != ZERO:
        for field in ("%at", "%an"):
            old = git(ORIG, "log", "-1", f"--format={field}", sample)
            new = git(UTF8, "log", "-1", f"--format={field}", mirrored)
            if old != new:
                fail(f"{field} changed for {sample}")

    messages = git(UTF8, "log", "--format=%B%x00", "master")
    for message in messages.split(b"\0"):
        if not message.strip():
            continue
        try:
            message.decode("utf-8")
        except UnicodeDecodeError:
            fail("a commit message is not UTF-8")
            break

    names = tip_names()
    present = set(names)
    for path in (
        "devel/~ac/lib/string/conv.f",
        "devel/~ac/lib/string/mime-decode.f",
        "devel/~ac/lib/string/bregexp/bregexp.h",
        "devel/~ac/lib/win/com/samples/ForthGUID.txt",
        "devel/~ac/lib/win/com/samples/ForthGUID.bin",
        "devel/~ac/lib/str2.f",
        "devel/~yz/prog/xmenu/mouse.ico",
        "devel/~mak/Win32For/src/486asm.f",
        "devel/~mak/OpenFirmware/lib/th.fth",
        "lib/asm/README.txt",
        "lib/asm/COPYASM.txt",
        "lib/asm/SUPPORT.txt",
        "lib/asm/486asm.txt",
        "lib/SPF.ERR",
        "lib/SPF.eng.ERR",
        "lib/ENVIR.SPF",
        "src/win/spf_win_envir.f",
        "tools/debian/README.Debian",
        "docs/HACKING.txt",
        "src/spf_module.f",
        "src/spf_xmlhelp.f",
        "devel/~ygrek/doc/docbook/xmlhelp-helper.f",
        "tools/doc/parts/html_header_1",
        "src/spf_error_decoding.f",
        "devel/~ygrek/lib/neilbawd/toolbelt.f",
        "devel/~ygrek/lib/fun/kkv.f",
    ):
        if path not in present:
            fail(f"missing {path}")
    for path in (
        "devel/~micro/sheduler/distrib/IN.LOG",
        "devel/~micro/SHEDULER/DISTRIB/IN.LOG",
        "devel/~moleg/samples/2007-11-30/att.zip",
        "devel/~yz/prog/xmenu/xmenu-add.rar",
        "devel/~mak/lib/Win32For/src/486asm.f",
        "devel/~mak/LIB/WIN32FOR/SRC/486asm.F",
    ):
        if path in present:
            fail(f"still present {path}")
    if any(path == "ac-lib3" or path.startswith("ac-lib3/") for path in names):
        fail("ac-lib3 is still present")
    for path in names:
        low = path.lower()
        if low.endswith((".exe", ".dll")) and not low.endswith(".exe.manifest"):
            fail(f"executable remains: {path}")
            break
    if not any(path.lower().endswith(".exe.manifest") for path in names):
        fail("exe.manifest files are missing")
    for needle in ("/COP-93/", "/FSL/", "/CFASM/", "/responseA/"):
        if not any(needle in f"/{path}/" for path in names):
            fail(f"{needle} is missing")

    if "devel/~ac/lib/string/conv.f" in present:
        conv = blob("devel/~ac/lib/string/conv.f")
        if b"0xC0 C," not in conv or b"0xA8 C," not in conv:
            fail("CONV.F tables were not rewritten")
    if "devel/~ac/lib/string/mime-decode.f" in present:
        mime = blob("devel/~ac/lib/string/mime-decode.f")
        if "Это тема в кодировке koi8-r без mime-кодирования".encode() not in mime:
            fail("mime-decode.f lost the KOI8-R sentence")
    if "devel/~ac/lib/string/bregexp/bregexp.h" in present:
        header = blob("devel/~ac/lib/string/bregexp/bregexp.h")
        if "Visual Basic からお使いのときは次のDeclare文を使ってください。".encode() not in header:
            fail("bregexp.h was not decoded as SJIS-WIN")
    if "devel/~ac/lib/win/com/samples/ForthGUID.txt" in present:
        guid = blob("devel/~ac/lib/win/com/samples/ForthGUID.txt")
        if b"\0" in guid or not guid.decode("utf-8").startswith("{C6DFBA32"):
            fail("ForthGUID.txt is not the UTF-8 GUID")
    upper_src = next(
        (
            old for old, subject in (
                line.split(" ", 1)
                for line in git(ORIG, "log", "master", "--format=%H %s").decode("utf-8", "replace").splitlines()
            )
            if old.startswith("601026a4") or subject.startswith("Do not depend on devel")
        ),
        None,
    )
    upper_new = mapping.get(upper_src or "")
    if not upper_new or upper_new == ZERO:
        fail("lib/ext/uppercase.f at 601026a4 is not in the rewritten extraction")
    else:
        added = git(UTF8, "cat-file", "-p", f"{upper_new}:lib/ext/uppercase.f")
        if "[CHAR] а".encode() not in added or "[CHAR] я".encode() not in added or b"0xD0" in added:
            fail("UTF-8 uppercase.f rewrote [CHAR] from its lead byte")
    if "lib/ext/uppercase.f" in present and b"0xE0" not in blob("lib/ext/uppercase.f"):
        fail("cp1251 uppercase.f did not rewrite [CHAR]")
    if "src/spf.f" in present and b"src/win/spf_win_io.f" not in blob("src/spf.f"):
        fail("src/spf.f did not gain forward slashes")
    if "src/spf_stub.f" in present and b"lib/ext/spf-asm.f" not in blob("src/spf_stub.f"):
        fail("src/spf_stub.f did not gain the stored spf-asm path")
    if "src/spf_xmlhelp.f" in present and b"UTF-8" not in blob("src/spf_xmlhelp.f"):
        fail("src/spf_xmlhelp.f does not name UTF-8")
    if "devel/~ygrek/doc/docbook/xmlhelp-helper.f" in present:
        helper = blob("devel/~ygrek/doc/docbook/xmlhelp-helper.f")
        if b'S" xmlhelp.f" INCLUDED' not in helper or b'S" devel/~ygrek/doc/docbook/xmlhelp.f"' in helper:
            fail("xmlhelp.f include gained a directory")
    if "tools/doc/parts/html_header_1" in present:
        header = blob("tools/doc/parts/html_header_1")
        if b"charset=UTF-8" not in header or b"windows-1251" in header.lower():
            fail("html_header_1 still names windows-1251")
    if "src/spf_error_decoding.f" in present:
        err = blob("src/spf_error_decoding.f")
        if b': ERR-CATALOG-ENCODING ( -- sd ) S" utf-8" ;' not in err or b"ibm866" in err:
            fail("spf_error_decoding.f does not name utf-8")
        catalog_msg = git(
            UTF8, "log", "--grep=FEA src -- auto-select error messages language", "--format=%B",
        )
        if b"ibm866" in catalog_msg or b'"utf-8"' not in catalog_msg:
            fail("the error-catalog commit still names ibm866")
    if "devel/~mlg/ScatColn/ScatteredColonDef.html" in present:
        page = blob("devel/~mlg/ScatColn/ScatteredColonDef.html")
        if "ver. 1 — published".encode() not in page or "ver.2.1 — converted".encode() not in page:
            fail("ScatteredColonDef.html lost the em dashes")
    if "devel/~ygrek/lib/neilbawd/toolbelt.f" in present:
        toolbelt = blob("devel/~ygrek/lib/neilbawd/toolbelt.f")
        if "только для n>0".encode() not in toolbelt:
            fail("toolbelt.f was not decoded as CP866")
    kkv_path = "devel/~ygrek/lib/fun/kkv.f"
    if kkv_path in present:
        page = blob(kkv_path)
        text = page.decode("utf-8")
        if not text.startswith("\\ $Id: devel/~ygrek/lib/fun/kkv.f,v since-"):
            fail("kkv.f did not expand $Id$")
        if text.count("$Revision: since-") < 2:
            fail("kkv.f did not expand both $Revision$ keywords")
        if not re.search(r"\$Date: \d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2} \$ SLITERAL", text):
            fail("kkv.f did not expand $Date$")
        for line in (
            ": $Date: kkv-extract ; IMMEDIATE",
            ": $Revision: kkv-extract ; IMMEDIATE",
            ": $Id: kkv-extract ; IMMEDIATE",
        ):
            if line not in text:
                fail("kkv.f rewrote a keyword definition")
                break
        revs = git(UTF8, "log", "--format=%H", "--", kkv_path).decode().split()
        if len(revs) >= 2:
            older = git(UTF8, "show", f"{revs[1]}:{kkv_path}")
            if _rcs_values(page) != _rcs_values(older):
                fail("kkv.f reused a different RCS value than the previous revision")

    for path in names:
        if _is_binary_ext(path):
            continue
        data = blob(path)
        if _is_binary_magic(data):
            continue
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            fail(f"not UTF-8: {path}")
            break

    print(f"orig {ORIG} {orig_count} commits")
    print(f"utf8 {UTF8} {utf8_count} commits")
    reads = MAP.parent / "blob-reads.txt"
    if reads.exists():
        report = reads.read_text(encoding="utf-8")
        print(report.strip())
        if "root commit did not read" in report or "no one-file" in report or "read more than" in report:
            fail("blob-body reads did not follow the commit delta")
        if utf8_count != 261 or orig_count != 280:
            fail(f"expected 280 commits to become 261, got {orig_count} -> {utf8_count}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Convert the R10 extraction and check the result.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="remove the target repository if it exists, then convert it again",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="print each git command before it runs",
    )
    args = parser.parse_args(argv)
    if args.verbose:
        enable_git_trace()
    if not (ORIG / ".git").exists():
        raise SystemExit(f"missing {ORIG}; run rewrite/extract_r10.py first")
    if args.force or not UTF8.exists():
        convert(force=args.force, verbose=args.verbose)
    else:
        print(f"using existing {UTF8}")
    problems = check()
    if problems:
        for problem in problems:
            print("FAIL", problem)
        return 1
    print("extraction conversion passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
