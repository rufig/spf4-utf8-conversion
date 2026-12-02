"""Classify every blob that appears on master. The source repository is not modified."""

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rewrite"))

from spf_rewrite.roles import BlobBytes, BlobId, OrigPath
from spf_rewrite.rules import EMPTY_BLOB, Lists, Stop, _removed, is_archive, is_exe_dll
from spf_rewrite.sourceguard import SOURCE, TEST_DIR, git_read, target_maps
from spf_rewrite.text import classify_bytes


def git(*args: str) -> bytes:
    return subprocess.check_output(git_read(SOURCE, *args), stderr=subprocess.DEVNULL)


def each_blob_path() -> Iterator[tuple[BlobId, OrigPath]]:
    text = git("log", "master", "--raw", "--no-abbrev", "--pretty=format:%H")
    seen = set()
    for line in text.splitlines():
        if not line or line.startswith(b"commit ") or not line.startswith(b":"):
            continue
        parts = line.split(b"\t")
        fields = parts[0].split()
        if len(fields) < 4:
            continue
        oid = fields[3].decode("ascii")
        if len(oid) != 40 or set(oid) == {"0"}:
            continue
        name = parts[-1].decode("utf-8", "surrogateescape")
        key = (oid, name)
        if key in seen:
            continue
        seen.add(key)
        yield oid, name


def load_blobs(oids: list[BlobId]) -> dict[BlobId, BlobBytes | None]:
    order = TEST_DIR / "blob-order.txt"
    order.parent.mkdir(parents=True, exist_ok=True)
    order.write_text("".join(oid + "\n" for oid in oids), encoding="ascii")
    handle = order.open("rb")
    proc = subprocess.Popen(
        git_read(SOURCE, "cat-file", "--batch"),
        stdin=handle,
        stdout=subprocess.PIPE,
    )
    blobs = {}
    for oid in oids:
        header = proc.stdout.readline()
        parts = header.split()
        if len(parts) < 3 or parts[1] != b"blob":
            if len(parts) >= 3 and parts[1] not in (b"missing",):
                try:
                    size = int(parts[2])
                except ValueError:
                    size = 0
                if size:
                    proc.stdout.read(size + 1)
            blobs[oid] = None
            continue
        size = int(parts[2])
        blobs[oid] = proc.stdout.read(size)
        proc.stdout.read(1)
    proc.wait()
    handle.close()
    return blobs


def main() -> int:
    lists = Lists()
    tip = git("ls-tree", "-r", "--name-only", "master").decode("utf-8", "surrogateescape").splitlines()
    lists.set_tip_archives(tip)
    pairs = list(each_blob_path())
    print(f"pairs {len(pairs)}", flush=True)
    blobs = load_blobs(list(dict.fromkeys(oid for oid, _path in pairs)))
    stops = []
    checked = 0
    for oid, path in pairs:
        data = blobs.get(oid)
        if data is None:
            continue
        if oid == EMPTY_BLOB or _removed(lists, path) or is_exe_dll(path):
            continue
        if is_archive(path):
            if path in lists.tip_archives and path not in lists.archives:
                stops.append(f"{oid} {path}: archive at the tip has no unpack or remove decision")
            continue
        checked += 1
        try:
            classify_bytes(lists, path, data)
        except Stop as exc:
            stops.append(f"{oid} {path}: {exc}")
        if checked % 2000 == 0:
            print(f"classified {checked} stops {len(stops)}", flush=True)
    report_dir = target_maps()
    report_dir.mkdir(parents=True, exist_ok=True)
    out = report_dir / "classify-stops.txt"
    out.write_text("\n".join(stops) + ("\n" if stops else ""), encoding="utf-8")
    print(f"blobs {checked} stops {len(stops)} report {out}")
    return 1 if stops else 0


if __name__ == "__main__":
    raise SystemExit(main())
