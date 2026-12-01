"""Path lists and the per-tree path rewrite."""

from pathlib import Path

LISTS = Path(__file__).resolve().parents[1] / "lists"
ARCHIVE_SUFFIXES = (".rar", ".zip", ".7z", ".tar", ".gz", ".tgz", ".bz2")
EMPTY_BLOB = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"


class Stop(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


def _lines(name):
    text = (LISTS / name).read_text(encoding="utf-8")
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


class Lists:
    def __init__(self):
        self.remove = _lines("remove.txt")
        self.remove_prefixes = [x for x in self.remove if x.endswith("/")]
        self.remove_exact = [x for x in self.remove if "/" in x and not x.endswith("/")]
        self.remove_basenames = [x for x in self.remove if "/" not in x]
        self.exe = set(_lines("exe-dll-tip.txt") + _lines("exe-dll-history.txt"))
        self.exe_basenames = {Path(p).name.casefold() for p in self.exe}
        self.override = {}
        for line in _lines("encoding-override.txt"):
            path, charset = line.split("\t")
            self.override[path.casefold()] = charset
        self.binary = {p.casefold() for p in _lines("binary.txt")}
        self.explicit = {}
        for line in _lines("explicit-renames.txt"):
            old, new = line.split("\t")
            self.explicit[old] = new
        pairs = []
        for line in _lines("directory-renames.txt"):
            old, new = line.split("\t")
            pairs.append((old, new))
        self.dir_renames = sorted(pairs, key=lambda pair: len(pair[0]), reverse=True)
        self.stay = set(_lines("directory-stay.txt"))
        self.frozen = set(_lines("frozen-names.txt"))
        self.archives = {}
        for line in _lines("archives.txt"):
            parts = line.split("\t")
            path, action = parts[0], parts[1]
            dest = parts[2] if len(parts) > 2 else ""
            self.archives[path] = (action, dest)
        self.tip_archives = set()

    def set_tip_archives(self, paths):
        self.tip_archives = {p for p in paths if is_archive(p)}


def is_archive(path):
    low = path.lower()
    return low.endswith(ARCHIVE_SUFFIXES)


def is_manifest(path):
    return path.lower().endswith(".exe.manifest")


def is_exe_dll(path):
    low = path.lower()
    return (low.endswith(".exe") or low.endswith(".dll")) and not is_manifest(path)


def _removed(lists, path):
    if path in lists.remove_exact or path in lists.remove_basenames:
        return True
    for prefix in lists.remove_prefixes:
        if path.startswith(prefix):
            return True
    name = path.rsplit("/", 1)[-1]
    return name in lists.remove_basenames


def _apply_prefix(path, old, new):
    if path == old or path.startswith(old + "/"):
        return new + path[len(old):]
    return None


def _all_caps_component(name):
    letters = [c for c in name if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


def _rename_basename(lists, path, base):
    if path in lists.frozen:
        return base
    if path in lists.explicit:
        return lists.explicit[path].rsplit("/", 1)[-1]
    if base == "description":
        return "description.txt"
    stem, dot, ext = base.rpartition(".")
    if not dot:
        stem, ext = base, ""
    if stem.casefold() == "author" and ext:
        return "AUTHOR." + ext.lower()
    if stem.startswith("README") or stem.startswith("HACKING"):
        return stem + (("." + ext.lower()) if ext else "")
    if _all_caps_component(stem):
        stem = "".join(c.lower() if c.isalpha() else c for c in stem)
    if ext:
        ext = ext.lower()
        return stem + "." + ext
    return stem


def prepare_paths(lists, entries):
    """Prefix moves, removals, and archive decisions. Unpack archives stay."""
    items = dict(entries)

    def move_prefix(old, new):
        keys = [p for p in list(items) if p == old or p.startswith(old + "/")]
        for path in keys:
            rest = path[len(old):]
            dest = new + rest
            blob = items.pop(path)
            if dest in items:
                continue
            items[dest] = blob

    move_prefix("ac-lib3", "devel/~ac/lib")
    move_prefix("devel/~mak/LIB/WIN32FOR", "devel/~mak/WIN32FOR")

    for path in list(items):
        blob_id, _mode = items[path]
        if blob_id == EMPTY_BLOB or _removed(lists, path):
            del items[path]
            continue
        if is_exe_dll(path):
            if path not in lists.exe:
                raise Stop(f"new exe or dll is not on a list: {path}")
            del items[path]
            continue
        if is_archive(path):
            spec = lists.archives.get(path)
            if spec is None and path in lists.tip_archives:
                raise Stop(f"archive at the tip has no unpack or remove decision: {path}")
            if spec is None or spec[0] == "remove":
                del items[path]

    return items


def finish_paths(lists, items):
    """Directory renames and filename rules. items has no archives left."""
    renamed = {}
    for path, blob in list(items.items()):
        new = path
        for old, dest in lists.dir_renames:
            hit = _apply_prefix(new, old, dest)
            if hit is not None:
                new = hit
        parts = new.split("/")
        for part in parts[:-1]:
            if _all_caps_component(part) and part not in lists.stay:
                raise Stop(f"all-caps directory is not on the rename or stay list: {new}")
        if new in lists.frozen:
            final = new
        elif new in lists.explicit:
            final = lists.explicit[new]
        else:
            parent, _, base = new.rpartition("/")
            base = _rename_basename(lists, new, base)
            final = f"{parent}/{base}" if parent else base
        if final in renamed:
            raise Stop(f"path collision: {path} and another file both become {final}")
        renamed[final] = (blob, path)

    out = {}
    pairs = []
    for final, (blob, old) in renamed.items():
        out[final] = blob
        if final != old:
            pairs.append((old, final))
    return out, pairs
