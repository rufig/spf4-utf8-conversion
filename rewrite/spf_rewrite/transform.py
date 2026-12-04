"""Apply path and content rules to one source tree."""

import hashlib
import subprocess
import tempfile
from pathlib import Path

from .roles import (
    AuthorDate, AuthorName, BlobBytes, BlobId, BlobReader, BlobRef, Classified,
    ContentId, Entries, FileText, Finished, FoldedPath, MessageBytes, MessageText, Mode,
    NewPath, OrigPath, ParentFiles, Rendered, RenamePath, ShortHash, SourceFiles,
    StampRcs, TreeMeta,
)
from .rules import (
    EMPTY_BLOB, Lists, Stop, directory_renamed, finish_paths, forced_relocate,
    is_archive, is_exe_dll, normalized_stored, prepare_paths, relocate, stored_name,
    _removed,
)
from .text import (
    author_stamp_rcs, classify_bytes, expand_rcs, rewrite_includes, rewrite_message,
)


def content_id(data: BlobBytes) -> ContentId:
    return hashlib.sha1(data).hexdigest()


def stale_paths(source: SourceFiles, owner: dict[NewPath, OrigPath], meta: TreeMeta, seeds: set[OrigPath]) -> set[OrigPath]:
    """Source paths in seeds whose blob differs from the origin on the kept ancestor."""
    if not seeds:
        return set()
    owned: dict[OrigPath, list[NewPath]] = {}
    for stored, who in owner.items():
        if who in seeds:
            owned.setdefault(who, []).append(stored)
    found: set[OrigPath] = set()
    for path in seeds:
        item = source.get(path)
        if item is None:
            continue
        blob = item[0]
        for stored in owned.get(path, ()):
            record = meta.get(stored)
            if record and record[2] and record[2] != blob:
                found.add(path)
                break
    return found


class Delta:
    """One commit's carried tree and the file_changes to emit."""

    def __init__(self, meta: TreeMeta, source: SourceFiles, owner: dict[NewPath, OrigPath], texts: ParentFiles, rendered: Rendered, deleted: list[NewPath]) -> None:
        self.meta = meta
        self.source = source
        self.owner = owner
        self.texts = texts
        self.rendered = rendered
        self.deleted = deleted

class Engine:
    def __init__(self, lists: Lists | None = None, read_blob: BlobReader | None = None) -> None:
        self.lists = lists or Lists()
        self.read_blob = read_blob
        self.text_cache: dict[tuple[str, FoldedPath], Classified] = {}
        self.archive_cache: dict[BlobId, list[tuple[OrigPath, BlobBytes]]] = {}
        self.blob_reads: set[BlobId] = set()

    def load(self, blob_id: BlobRef) -> BlobBytes:
        if isinstance(blob_id, tuple) and blob_id[0] == "raw":
            return blob_id[1]
        if self.read_blob is None:
            raise Stop("no blob reader")
        self.blob_reads.add(blob_id)
        return self.read_blob(blob_id)

    def extract(self, blob_id: BlobId, data: BlobBytes) -> list[tuple[OrigPath, BlobBytes]]:
        if blob_id in self.archive_cache:
            return self.archive_cache[blob_id]
        with tempfile.TemporaryDirectory(prefix="spf-unrar-") as tmp:
            archive = Path(tmp) / "archive.rar"
            archive.write_bytes(data)
            out = Path(tmp) / "out"
            out.mkdir()
            proc = subprocess.run(
                ["unrar", "x", "-o+", "-y", str(archive), str(out) + "/"],
                capture_output=True, check=False,
            )
            if proc.returncode != 0:
                raise Stop("unrar failed: " + proc.stderr.decode("utf-8", "replace")[:500])
            members = []
            for file in sorted(out.rglob("*")):
                if file.is_file():
                    members.append((file.relative_to(out).as_posix(), file.read_bytes()))
        if not members:
            raise Stop("unrar extracted no files")
        self.archive_cache[blob_id] = members
        return members

    def body(self, path: NewPath, blob_id: BlobRef, data: BlobBytes) -> Classified:
        key = (blob_id if isinstance(blob_id, str) else hashlib.sha1(data).hexdigest(), path.casefold())
        if key not in self.text_cache:
            kind, text = classify_bytes(self.lists, path, data)
            self.text_cache[key] = (kind, text)
        return self.text_cache[key]

    def prepare_tree(self, entries: Entries) -> tuple[Finished, list[RenamePath]]:
        """Prefix moves, unpack, and renames. The result is the stored tree."""
        items = prepare_paths(self.lists, entries)
        for path in list(items):
            spec = self.lists.archives.get(path)
            if not (is_archive(path) and spec and spec[0] == "unpack"):
                continue
            blob_id, mode = items.pop(path)
            data = self.load(blob_id)
            for name, payload in self.extract(blob_id, data):
                dest = spec[1].rstrip("/") + "/" + name
                if dest in items:
                    raise Stop(f"unpacked file collides with {dest}")
                marker = ("raw", payload)
                items[dest] = (marker, mode)
        return finish_paths(self.lists, items)

    def _render(self, path: NewPath, blob_id: BlobRef, mode: Mode, when: StampRcs, author: AuthorName, parent_short: ShortHash, previous: FileText) -> tuple[BlobBytes, Mode, FileText | None]:
        data = self.load(blob_id)
        if mode.startswith("120"):
            return data, mode, None
        kind, text = self.body(path, blob_id, data)
        if kind == "binary" or text is None:
            return data, mode, None
        if "\\" in text or "/" in text:
            text = rewrite_includes(text, self.lists)
        if "$Date$" in text or "$Revision$" in text or "$Id$" in text:
            # Parent text is keyed by the stored path. A rename finds none
            # at the new path, so each bare keyword is expanded fresh and
            # $Id$ names the new path. An already expanded keyword stays.
            text = expand_rcs(text, path, when, author, parent_short, previous)
        return text.encode("utf-8"), mode, text

    def apply_delta(self, changes: list[tuple[str, OrigPath, BlobId | None, Mode | None]], parent_source: SourceFiles, parent_meta: TreeMeta, parent_owner: dict[NewPath, OrigPath], parent_texts: ParentFiles, when: StampRcs, author: AuthorName, parent_short: ShortHash, stale: set[OrigPath] | None = None) -> Delta:
        """Normalize and decode the commit delta. Untouched target files stay carried.

        stale is the source paths a dropped parent changed without changing the
        rewritten ancestor. Only those paths are compared again.
        """
        self.blob_reads = set()
        self.planned_sources: set[OrigPath] = set()
        source = dict(parent_source)
        removed: list[OrigPath] = []
        modified: list[tuple[OrigPath, BlobId, Mode, bool]] = []
        for kind, path, blob, mode in changes:
            if kind == "D":
                source.pop(path, None)
                removed.append(path)
                continue
            if blob is None or mode is None or mode.startswith("160"):
                source.pop(path, None)
                removed.append(path)
                continue
            modified.append((path, blob, mode, path not in parent_source))
            source[path] = (blob, mode)
        if stale:
            already = {item[0] for item in modified}
            for path in stale_paths(source, parent_owner, parent_meta, set(stale)):
                if path in already:
                    continue
                blob, mode = source[path]
                modified.append((path, blob, mode, False))
        origin_paths = set(source)
        meta = dict(parent_meta)
        owner = dict(parent_owner)
        texts = dict(parent_texts)
        deleted: set[NewPath] = set()

        def drop_owned(source_path: OrigPath) -> None:
            for stored, who in list(owner.items()):
                if who != source_path:
                    continue
                deleted.add(stored)
                meta.pop(stored, None)
                owner.pop(stored, None)
                texts.pop(stored, None)

        def delete_stored(stored: NewPath) -> None:
            if stored not in meta and stored not in owner:
                return
            deleted.add(stored)
            meta.pop(stored, None)
            owner.pop(stored, None)
            texts.pop(stored, None)

        for path in removed:
            relocated = forced_relocate(path)
            if (
                _removed(self.lists, relocated)
                or is_exe_dll(relocated)
                or is_archive(path)
                or is_archive(relocated)
            ):
                drop_owned(path)
                continue
            stored = normalized_stored(self.lists, path)
            case_only = path.casefold() == stored.casefold()
            if directory_renamed(self.lists, path) and stored in parent_meta and not case_only:
                raise Stop(f"removing {path} stops because {stored} is already in the target")
            if directory_renamed(self.lists, path) and not case_only:
                drop_owned(path)
            else:
                delete_stored(stored)

        planned: list[tuple[OrigPath, NewPath, BlobRef, Mode, BlobId]] = []

        def plan_file(path: OrigPath, blob: BlobId, mode: Mode, is_new: bool) -> None:
            self.planned_sources.add(path)
            relocated = relocate(path, origin_paths)
            if relocated is None:
                drop_owned(path)
                return
            if blob == EMPTY_BLOB or _removed(self.lists, relocated):
                drop_owned(path)
                return
            if is_exe_dll(relocated):
                if relocated not in self.lists.exe and path not in self.lists.exe:
                    raise Stop(f"new exe or dll is not on a list: {relocated}")
                drop_owned(path)
                return
            if is_archive(relocated) or is_archive(path):
                spec = self.lists.archives.get(relocated) or self.lists.archives.get(path)
                if spec is None and (relocated in self.lists.tip_archives or path in self.lists.tip_archives):
                    raise Stop(f"archive at the tip has no unpack or remove decision: {relocated}")
                if spec is None or spec[0] == "remove":
                    drop_owned(path)
                    return
                drop_owned(path)
                data = self.load(blob)
                for name, payload in self.extract(blob, data):
                    dest = spec[1].rstrip("/") + "/" + name
                    if dest in origin_paths:
                        raise Stop(f"unpacked file collides with {dest}")
                    planned.append((path, stored_name(self.lists, dest), ("raw", payload), mode, blob))
                return
            if forced_relocate(path) != path and not is_new and stored_name(self.lists, relocated) not in meta:
                absent = stored_name(self.lists, relocated)
                raise Stop(f"{path} was changed and {absent} is absent from the target")
            planned.append((path, stored_name(self.lists, relocated), blob, mode, blob))

        for path, blob, mode, is_new in modified:
            plan_file(path, blob, mode, is_new)

        seen: dict[NewPath, OrigPath] = {}
        for source_path, stored, _blob, _mode, _origin in planned:
            other_new = seen.get(stored)
            if other_new is not None and other_new != source_path:
                raise Stop(f"path collision: {source_path} and {other_new} both become {stored}")
            seen[stored] = source_path
            other = owner.get(stored)
            if other is not None and other != source_path and other in origin_paths:
                if relocate(other, origin_paths) is not None:
                    raise Stop(f"path collision: {source_path} and {other} both become {stored}")
                drop_owned(other)
            if other is None and stored in meta and source_path not in parent_source:
                live = [
                    candidate for candidate in origin_paths
                    if candidate != source_path
                    and (moved := relocate(candidate, origin_paths)) is not None
                    and stored_name(self.lists, moved) == stored
                ]
                if live:
                    raise Stop(f"path collision: {source_path} and {live[0]} both become {stored}")

        rendered: Rendered = {}
        for source_path, stored, blob, mode, origin in planned:
            data, out_mode, text = self._render(
                stored, blob, mode, when, author, parent_short,
                parent_texts.get(stored, ""),
            )
            previous = parent_meta.get(stored)
            meta[stored] = (out_mode, content_id(data), origin)
            owner[stored] = source_path
            if text is None:
                texts.pop(stored, None)
            else:
                texts[stored] = text
            if previous is None or previous[0] != out_mode or previous[1] != content_id(data):
                rendered[stored] = (data, out_mode)
        gone = sorted(path for path in deleted if path not in meta)
        return Delta(meta, source, owner, texts, rendered, gone)

    def transform_tree(self, entries: Entries, when: StampRcs, author: AuthorName, parent_short: ShortHash, parent_files: ParentFiles | None = None) -> tuple[Rendered, list[RenamePath]]:
        """Whole source tree, used by the tip check. History passes only the commit delta."""
        parent_files = parent_files or {}
        changes = [("M", path, blob, mode) for path, (blob, mode) in entries.items()]
        delta = self.apply_delta(changes, {}, {}, {}, parent_files, when, author, parent_short)
        pairs = []
        for stored, source in delta.owner.items():
            moved = forced_relocate(source)
            if stored != moved and not is_archive(moved):
                pairs.append((moved, stored))
        return delta.rendered, pairs


def tree_message(message: MessageText | MessageBytes, lists: Lists) -> MessageBytes:
    return rewrite_message(message, lists)


def stamp_from(author_date: AuthorDate | bytes) -> StampRcs:
    return author_stamp_rcs(author_date)
