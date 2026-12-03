"""Record the charset of each blob on master. The source repository is not modified.

The encoding file is {target}.maps/encoding.txt. One line is a blob id and its
charset, separated by a tab. A blob whose charset cannot be decided is listed
by id in {target}.maps/unknown-encoding.txt. An id already in the encoding
file is kept and is not detected again.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rewrite"))

from classify_blobs import each_blob_path, load_blobs
from spf_rewrite.rules import EMPTY_BLOB, Stop
from spf_rewrite.sourceguard import target_maps
from spf_rewrite.text import detect_encoding


def read_encoding(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    found: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        oid, charset = line.split("\t", 1)
        found[oid] = charset
    return found


def write_lines(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def main() -> int:
    maps = target_maps()
    encoding_path = maps / "encoding.txt"
    unknown_path = maps / "unknown-encoding.txt"
    known = read_encoding(encoding_path)
    oids = list(dict.fromkeys(oid for oid, _path in each_blob_path() if oid != EMPTY_BLOB))
    needed = [oid for oid in oids if oid not in known]
    print(f"blobs {len(oids)} cached {len(oids) - len(needed)} new {len(needed)}", flush=True)
    blobs = load_blobs(needed) if needed else {}
    unknown: list[str] = []
    checked = 0
    for oid in needed:
        data = blobs.get(oid)
        if data is None:
            unknown.append(oid)
            continue
        try:
            known[oid] = detect_encoding(data)
        except Stop:
            unknown.append(oid)
        checked += 1
        if checked % 2000 == 0:
            print(f"detected {checked} unknown {len(unknown)}", flush=True)
    write_lines(encoding_path, [f"{oid}\t{known[oid]}" for oid in sorted(known)])
    write_lines(unknown_path, sorted(unknown))
    print(f"encoding {len(known)} unknown {len(unknown)} file {encoding_path}")
    return 1 if unknown else 0


if __name__ == "__main__":
    raise SystemExit(main())
