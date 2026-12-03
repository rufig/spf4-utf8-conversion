"""Record include spellings that differ in letter case at the source tip.

The source repository is read and never modified. The list is written in
this repository, as rewrite/lists/case-spelling.txt. --check compares a
fresh scan with that file and does not write.
"""

import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rewrite"))

from spf_rewrite.roles import BlobBytes, BlobId, CommitId, Entries, Finished, IncludeOperand
from spf_rewrite.rules import Lists, is_archive
from spf_rewrite.sourceguard import SOURCE, git_read, refuse_write
from spf_rewrite.text import (
    _is_binary_ext, _is_binary_magic, case_spellings, include_operands,
)
from spf_rewrite.transform import Engine

LIST_PATH = ROOT / "rewrite" / "lists" / "case-spelling.txt"


def git(*args: str) -> bytes:
    return subprocess.check_output(git_read(SOURCE, *args), stderr=subprocess.DEVNULL)


def load_blobs(oids: list[BlobId]) -> dict[BlobId, BlobBytes]:
    proc = subprocess.Popen(
        git_read(SOURCE, "cat-file", "--batch"),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )

    def feed() -> None:
        assert proc.stdin is not None
        proc.stdin.write("".join(f"{oid}\n" for oid in oids).encode())
        proc.stdin.close()

    thread = threading.Thread(target=feed)
    thread.start()
    blobs: dict[BlobId, BlobBytes] = {}
    assert proc.stdout is not None
    for oid in oids:
        header = proc.stdout.readline()
        parts = header.split()
        if len(parts) < 3 or parts[0].decode() != oid or parts[1] != b"blob":
            thread.join()
            proc.wait()
            raise SystemExit(f"missing blob {oid}")
        size = int(parts[2])
        blobs[oid] = proc.stdout.read(size)
        proc.stdout.read(1)
    thread.join()
    code = proc.wait()
    if code != 0:
        raise SystemExit(f"git cat-file --batch exited {code}")
    return blobs


def tip_entries() -> tuple[CommitId, Entries]:
    tip = git("rev-parse", "master").decode().strip()
    raw = git("ls-tree", "-r", "-z", "master")
    entries: Entries = {}
    for row in raw.split(b"\0"):
        if not row:
            continue
        meta, path = row.split(b"\t", 1)
        mode, kind, oid = meta.split()
        if kind != b"blob":
            continue
        entries[path.decode("utf-8", "surrogateescape")] = (
            oid.decode("ascii"), mode.decode("ascii"),
        )
    return tip, entries


def collect_operands(finished: Finished, blobs: dict[BlobId, BlobBytes], lists: Lists) -> list[IncludeOperand]:
    found: list[IncludeOperand] = []
    for path, (blob_id, mode) in finished.items():
        if mode.startswith("120"):
            continue
        data = blob_id[1] if isinstance(blob_id, tuple) else blobs.get(blob_id)
        if not data:
            continue
        if (
            path.casefold() in lists.binary
            or _is_binary_ext(path)
            or is_archive(path)
            or _is_binary_magic(data)
        ):
            continue
        if b"INCLUDE" not in data and b"REQUIRE" not in data and b'S" ' not in data:
            continue
        found.extend(include_operands(data.decode("latin-1")))
    return found


def render(tip: CommitId, lines: list[str]) -> str:
    body = "\n".join(lines)
    if body:
        body += "\n"
    return f"# tip {tip}\n{body}"


def scan() -> tuple[CommitId, str]:
    tip, entries = tip_entries()
    lists = Lists()
    lists.set_tip_archives(entries)
    oids = list(dict.fromkeys(oid for oid, _mode in entries.values()))
    blobs = load_blobs(oids)
    engine = Engine(lists, read_blob=blobs.__getitem__)
    finished, _pairs = engine.prepare_tree(entries)
    operands = collect_operands(finished, blobs, lists)
    lines = case_spellings(set(finished), operands)
    return tip, render(tip, lines)


def main(argv: list[str] | None = None) -> int:
    check = "--check" in (sys.argv[1:] if argv is None else argv)
    tip, text = scan()
    if check:
        current = LIST_PATH.read_text(encoding="utf-8") if LIST_PATH.is_file() else ""
        if current != text:
            raise SystemExit(
                "case-spelling.txt does not match the source tip; "
                "run python3 rewrite/scan_case.py"
            )
        print(f"case-spelling.txt matches {tip}")
        return 0
    refuse_write(LIST_PATH)
    LIST_PATH.write_text(text, encoding="utf-8")
    print(f"wrote {LIST_PATH} from {tip}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
