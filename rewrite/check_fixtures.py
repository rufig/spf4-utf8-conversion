"""R10 checks. Reads the source repository and, when it exists, the rewritten clone."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rewrite"))

from spf_rewrite.roles import BlobBytes, BlobId, CommitId, CommitMap, OrigPath
from spf_rewrite.rules import Lists, Stop
from spf_rewrite.sourceguard import SOURCE, TARGET, git_read, refuse_write, target_maps
from spf_rewrite.transform import Engine

MIRROR = TARGET
MAP = target_maps() / "commit-map"


def git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.DEVNULL)


def fail(message: str) -> bool:
    print("FAIL", message)
    return False


def load_map() -> CommitMap:
    mapping = {}
    for line in MAP.read_text(encoding="utf-8").splitlines():
        if line.strip():
            old, new = line.split()
            mapping[old] = new
    return mapping


def blob_at(repo: Path, commit: CommitId, path: OrigPath) -> BlobBytes | None:
    try:
        return git(repo, "cat-file", "-p", f"{commit}:{path}")
    except subprocess.CalledProcessError:
        return None


def tip_names(repo: Path, commit: CommitId) -> set[OrigPath]:
    text = git(repo, "ls-tree", "-r", "--name-only", commit).decode("utf-8", "surrogateescape")
    return set(text.splitlines())


def check_mirror() -> bool:
    refuse_write(MIRROR)
    if not MIRROR.exists() or not MAP.exists():
        print("SKIP mirror: rewritten clone is not present")
        return False
    mapping = load_map()
    ok = True
    tip = git(MIRROR, "rev-parse", "master").decode().strip()
    names = tip_names(MIRROR, tip)

    def mapped(old: CommitId) -> CommitId | None:
        new = mapping.get(old)
        if not new or set(new) == {"0"}:
            ok_box.append(fail(f"no mirror commit for {old}"))
            return None
        return new

    ok_box = []
    for old, path in (("0dc389b4", "src/spf_module.f"), ("34755ff6", "src/spf_module.f")):
        new = mapping.get(old) or next((n for o, n in mapping.items() if o.startswith(old)), None)
        if not new or set(new) == {"0"}:
            ok = fail(f"{path} at {old} is not in the commit map") and ok
            continue
        data = blob_at(MIRROR, new, path)
        if data is None:
            ok = fail(f"{path} missing at {new}") and ok
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            ok = fail(f"{path} at {old} is not UTF-8") and ok
            continue
        if not any("а" <= ch <= "я" or "А" <= ch <= "Я" for ch in text):
            ok = fail(f"{path} at {old} has no Russian text") and ok

    for path in (
        "devel/~mlg/ScatColn/ScatteredColonDef.html",
        "devel/~ac/lib/string/bregexp/bregexp_dll.htm",
    ):
        data = blob_at(MIRROR, tip, path)
        if data is None:
            ok = fail(f"missing {path}") and ok
            continue
        text = data.decode("utf-8")
        if "utf-8" not in text.lower():
            ok = fail(f"{path} does not declare UTF-8") and ok
    html = blob_at(MIRROR, tip, "devel/~ac/lib/string/bregexp/bregexp_dll.htm")
    if html is not None and not all(token in html.decode("utf-8") for token in ("\\A", "\\Z", "\\G")):
        ok = fail("BREGEXP_DLL.htm lost \\A \\Z \\G")

    guid = blob_at(MIRROR, tip, "devel/~ac/lib/win/com/samples/ForthGUID.txt")
    if guid is None or b"\0" in guid or not guid.decode("utf-8").startswith("{C6DFBA32"):
        ok = fail("ForthGUID.txt is not the UTF-8 GUID")
    source_bin = subprocess.check_output(git_read(SOURCE, "cat-file", "-p", "master:devel/~ac/lib/win/com/samples/ForthGUID.bin"))
    mirror_bin = blob_at(MIRROR, tip, "devel/~ac/lib/win/com/samples/ForthGUID.bin")
    if mirror_bin != source_bin:
        ok = fail("ForthGUID.bin changed")

    conv = blob_at(MIRROR, tip, "devel/~ac/lib/string/conv.f")
    if conv is None or b"0xC0 C," not in conv or b"0xCF C," not in conv:
        ok = fail("CONV.F tables are missing")
    mime = blob_at(MIRROR, tip, "devel/~ac/lib/string/mime-decode.f")
    if mime is None or "Это тема в кодировке koi8-r без mime-кодирования".encode() not in mime:
        ok = fail("mime-decode.f line 223 is not the KOI8-R sentence")
    for path, token in (
        ("devel/~pinka/lib/lowercase.f", b"0xC0"),
        ("lib/ext/uppercase.f", b"0xE0"),
        ("devel/~ac/lib/string/uppercase.f", b"0xE0"),
    ):
        data = blob_at(MIRROR, tip, path)
        if data is None or token not in data:
            ok = fail(f"live [CHAR] was not rewritten in {path}")

    required = [
        "devel/~ac/lib/str2.f",
        "lib/asm/README.txt",
        "devel/~mak/Win32For/src/486asm.f",
        "devel/~mak/OpenFirmware",
        "devel/~pinka/samples/2007/httpd/responseA",
        "devel/~yz/prog/xmenu/mouse.ico",
        "lib/SPF.ERR",
        "lib/SPF.eng.ERR",
        "tools/debian/README.Debian",
        "docs/HACKING.txt",
    ]
    for path in required:
        if path not in names and not any(p.endswith("/" + path.split("/")[-1]) and path in p for p in names):
            if path not in names:
                ok = fail(f"missing {path}")
    absent = [
        "devel/~micro/sheduler/distrib/IN.LOG",
        "devel/~moleg/samples/2007-11-30/att.zip",
        "devel/~yz/prog/xmenu/xmenu-add.rar",
        "devel/~mak/lib/Win32For/src/486asm.f",
        "ac-lib3",
    ]
    for path in absent:
        if path in names or any(p == path or p.startswith(path + "/") for p in names):
            ok = fail(f"{path} is still present")
    for path in names:
        if path.lower().endswith((".exe", ".dll")) and not path.lower().endswith(".exe.manifest"):
            ok = fail(f"executable remains: {path}")
            break
    if not any("COP-93" in p or p.endswith("COP-93") or "/COP-93/" in f"/{p}/" for p in names):
        if not any("/COP-93/" in f"/{p}/" or p.startswith("COP-93/") for p in names):
            ok = fail("COP-93 was renamed")
    for needle in ("/FSL/", "/CFASM/"):
        if not any(needle in f"/{p}/" for p in names):
            ok = fail(f"{needle} is missing")
    doc = blob_at(MIRROR, tip, "lib/asm/486asm.txt")
    if doc is None or b"COPYASM.txt" not in doc or b"SUPPORT.txt" not in doc:
        ok = fail("486asm.txt does not name the renamed files")
    if ok:
        print("mirror fixtures passed")
    return ok


def check_samples() -> bool:
    """Transform the source tip in memory and check the same content rules."""
    lists = Lists()
    raw = git(SOURCE, "ls-tree", "-r", "-z", "master")
    entries = {}
    for row in raw.split(b"\0"):
        if not row:
            continue
        meta, path = row.split(b"\t", 1)
        mode, kind, oid = meta.split()
        if kind != b"blob":
            continue
        entries[path.decode()] = (oid.decode(), mode.decode())
    lists.set_tip_archives(entries)
    cache = {}

    def read_blob(oid: BlobId) -> BlobBytes:
        if oid not in cache:
            cache[oid] = subprocess.check_output(git_read(SOURCE, "cat-file", "-p", oid))
        return cache[oid]

    try:
        tip = git(SOURCE, "rev-parse", "master").decode().strip()
        rendered, _pairs = Engine(lists, read_blob).transform_tree(
            entries, "2020/01/01 00:00:00", "Test", "since-" + tip[:7],
        )
    except Stop as exc:
        return fail(f"tip transform stopped: {exc}")
    ok = True
    conv = rendered["devel/~ac/lib/string/conv.f"][0]
    if b"0xC0 C," not in conv or b"0xA8 C," not in conv or b"0xCF C," not in conv:
        ok = fail("CONV.F sample")
    mime = rendered["devel/~ac/lib/string/mime-decode.f"][0]
    if "Это тема в кодировке koi8-r без mime-кодирования".encode() not in mime:
        ok = fail("mime sample")
    guid = rendered["devel/~ac/lib/win/com/samples/ForthGUID.txt"][0]
    if guid != b"{C6DFBA32-DF7B-4829-AA3B-EE4F90ED5961}" or b"\0" in guid:
        ok = fail("ForthGUID sample")
    if "devel/~yz/prog/xmenu/mouse.ico" not in rendered:
        ok = fail("mouse.ico sample")
    if "devel/~yz/prog/xmenu/xmenu-add.rar" in rendered:
        ok = fail("xmenu archive sample")
    if "devel/~mak/Win32For/src/486asm.f" not in rendered:
        ok = fail("486asm sample")
    if ok:
        print(f"tip samples passed ({len(rendered)} files)")
    return ok


def main() -> int:
    samples = check_samples()
    mirror = check_mirror()
    return 0 if samples and mirror else 1


if __name__ == "__main__":
    raise SystemExit(main())
