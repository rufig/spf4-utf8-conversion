"""Path lists and the per-tree path rewrite."""

from collections.abc import Iterable
from pathlib import Path

from .roles import (
    ArchiveAction, BlobId, Charset, Component, Entries, Finished, FoldedBase,
    FoldedPath, ListName, NewPath, OrigPath, RenamePath, TreeItems,
)

LISTS = Path(__file__).resolve().parents[1] / "lists"
ARCHIVE_SUFFIXES = (".rar", ".zip", ".7z", ".tar", ".gz", ".tgz", ".bz2")
EMPTY_BLOB: BlobId = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"


class Stop(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _lines(name: ListName) -> list[str]:
    text = (LISTS / name).read_text(encoding="utf-8")
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


class Lists:
    def __init__(self) -> None:
        self.remove: list[OrigPath] = _lines("remove.txt")
        self.remove_prefixes: list[OrigPath] = [x for x in self.remove if x.endswith("/")]
        self.remove_exact: list[OrigPath] = [x for x in self.remove if "/" in x and not x.endswith("/")]
        self.remove_basenames: list[Component] = [x for x in self.remove if "/" not in x]
        self.exe: set[OrigPath] = set(_lines("exe-dll-tip.txt") + _lines("exe-dll-history.txt"))
        self.exe_basenames: set[FoldedBase] = {Path(p).name.casefold() for p in self.exe}
        self.override: dict[FoldedPath, Charset] = {}
        for line in _lines("encoding-override.txt"):
            path, charset = line.split("\t")
            self.override[path.casefold()] = charset
        self.binary: set[FoldedPath] = {p.casefold() for p in _lines("binary.txt")}
        self.explicit: dict[OrigPath, NewPath] = {}
        for line in _lines("explicit-renames.txt"):
            old, new = line.split("\t")
            self.explicit[old] = new
        pairs: list[RenamePath] = []
        for line in _lines("directory-renames.txt"):
            old, new = line.split("\t")
            pairs.append((old, new))
        self.dir_renames: list[RenamePath] = sorted(pairs, key=lambda pair: len(pair[0]), reverse=True)
        self.stay: set[OrigPath] = set(_lines("directory-stay.txt"))
        self.frozen: set[OrigPath] = set(_lines("frozen-names.txt"))
        self.archives: dict[OrigPath, tuple[ArchiveAction, str]] = {}
        for line in _lines("archives.txt"):
            parts = line.split("\t")
            path, action = parts[0], parts[1]
            dest = parts[2] if len(parts) > 2 else ""
            self.archives[path] = (action, dest)
        self.tip_archives: set[OrigPath] = set()
        self.case_dirs: dict[FoldedPath, NewPath] = {}
        self.case_files: dict[FoldedPath, NewPath] = {}
        for line in _lines("case-spelling.txt"):
            if line.endswith("/"):
                self.case_dirs[line.casefold()] = line
            else:
                self.case_files[line.casefold()] = line

    def set_tip_archives(self, paths: Iterable[OrigPath]) -> None:
        self.tip_archives = {p for p in paths if is_archive(p)}


def is_archive(path: OrigPath) -> bool:
    low = path.lower()
    return low.endswith(ARCHIVE_SUFFIXES)


def is_manifest(path: OrigPath) -> bool:
    return path.lower().endswith(".exe.manifest")


def is_exe_dll(path: OrigPath) -> bool:
    low = path.lower()
    return (low.endswith(".exe") or low.endswith(".dll")) and not is_manifest(path)


def _removed(lists: Lists, path: OrigPath) -> bool:
    if path in lists.remove_exact or path in lists.remove_basenames:
        return True
    for prefix in lists.remove_prefixes:
        if path.startswith(prefix):
            return True
    name = path.rsplit("/", 1)[-1]
    return name in lists.remove_basenames


def _apply_prefix(path: OrigPath, old: OrigPath, new: NewPath) -> NewPath | None:
    if path == old or path.startswith(old + "/"):
        return new + path[len(old):]
    return None


def _all_caps_component(name: Component) -> bool:
    letters = [c for c in name if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


def _apply_case_spelling(lists: Lists, path: OrigPath) -> tuple[NewPath, bool]:
    """Stored spelling from the case list. The bool is true when a file line matches."""
    recorded_file = lists.case_files.get(path.casefold())
    if recorded_file is not None:
        return recorded_file, True
    parts = path.split("/")
    spelled = parts[:]
    for index_at in range(1, len(parts)):
        prefix = "/".join(parts[:index_at]) + "/"
        recorded = lists.case_dirs.get(prefix.casefold())
        if recorded is None:
            continue
        listed = recorded.rstrip("/").split("/")
        if len(listed) == index_at:
            spelled[:index_at] = listed
    return "/".join(spelled), False


def _rename_basename(lists: Lists, path: OrigPath, base: Component) -> Component:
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


PREFIX_MOVES: tuple[tuple[OrigPath, NewPath], ...] = (
    ("ac-lib3", "devel/~ac/lib"),
    ("devel/~mak/LIB/WIN32FOR", "devel/~mak/WIN32FOR"),
)


def forced_relocate(path: OrigPath) -> OrigPath:
    """Prefix-move destination, whether or not that path is already present."""
    for old, new in PREFIX_MOVES:
        if path == old or path.startswith(old + "/"):
            return new + path[len(old):]
    return path


def relocate(path: OrigPath, origin: Iterable[OrigPath]) -> OrigPath | None:
    """Moved path, or None when the prefix destination is already in the origin tree."""
    present = origin if isinstance(origin, set) else set(origin)
    for old, new in PREFIX_MOVES:
        if path == old or path.startswith(old + "/"):
            dest = new + path[len(old):]
            if dest in present:
                return None
            return dest
    return path


def directory_renamed(lists: Lists, path: OrigPath) -> bool:
    """A prefix move or directory-renames.txt changes a directory of this origin path."""
    if forced_relocate(path) != path:
        return True
    for old, new in lists.dir_renames:
        if old != new and (path == old or path.startswith(old + "/")):
            return True
    return False


def stored_name(lists: Lists, path: OrigPath) -> NewPath:
    """Directory renames and filename rules for one path that is already relocated."""
    new = path
    for old, dest in lists.dir_renames:
        hit = _apply_prefix(new, old, dest)
        if hit is not None:
            new = hit
    parts = new.split("/")
    for index_at, part in enumerate(parts[:-1]):
        if not _all_caps_component(part):
            continue
        prefix = "/".join(parts[: index_at + 1]) + "/"
        if prefix in lists.stay or prefix.casefold() in lists.case_dirs:
            continue
        raise Stop(f"all-caps directory is not on the rename or stay list: {new}")
    if new in lists.frozen:
        final = new
    elif new in lists.explicit:
        final = lists.explicit[new]
    else:
        cased, file_hit = _apply_case_spelling(lists, new)
        if file_hit:
            final = cased
        else:
            parent, _, base = cased.rpartition("/")
            base = _rename_basename(lists, new, base)
            final = f"{parent}/{base}" if parent else base
    return final


def normalized_stored(lists: Lists, path: OrigPath) -> NewPath:
    """Stored path of an origin path, including a prefix move that the collision would drop."""
    return stored_name(lists, forced_relocate(path))


def operand_spelling(lists: Lists, path: OrigPath, origin: Iterable[OrigPath]) -> NewPath | None:
    """Stored spelling of an include operand, or None when the path is dropped or would stop."""
    moved = relocate(path, origin)
    if moved is None or _removed(lists, moved):
        return None
    try:
        return stored_name(lists, moved)
    except Stop:
        return None


def message_spelling(lists: Lists, path: OrigPath) -> NewPath | None:
    """Stored spelling of a path named in a commit message. A stop leaves the path unwritten."""
    try:
        return stored_name(lists, forced_relocate(path))
    except Stop:
        return None


def prepare_paths(lists: Lists, entries: Entries) -> TreeItems:
    """Prefix moves, removals, and archive decisions. Unpack archives stay."""
    items = dict(entries)

    def move_prefix(old: OrigPath, new: NewPath) -> None:
        keys = [p for p in list(items) if p == old or p.startswith(old + "/")]
        for path in keys:
            rest = path[len(old):]
            dest = new + rest
            blob = items.pop(path)
            if dest in items:
                continue
            items[dest] = blob

    for old, new in PREFIX_MOVES:
        move_prefix(old, new)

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


def finish_paths(lists: Lists, items: TreeItems) -> tuple[Finished, list[RenamePath]]:
    """Directory renames and filename rules. items has no archives left."""
    renamed = {}
    for path, blob in list(items.items()):
        final = stored_name(lists, path)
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
