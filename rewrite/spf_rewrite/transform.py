"""Apply path and content rules to one source tree."""

import hashlib
import subprocess
import tempfile
from pathlib import Path

from .rules import Lists, Stop, finish_paths, is_archive, prepare_paths
from .text import (
    author_stamp, build_path_index, classify_bytes, expand_rcs, rewrite_includes,
    rewrite_message,
)

class Engine:
    def __init__(self, lists=None, read_blob=None):
        self.lists = lists or Lists()
        self.read_blob = read_blob
        self.text_cache = {}
        self.archive_cache = {}

    def load(self, blob_id):
        if isinstance(blob_id, tuple) and blob_id[0] == "raw":
            return blob_id[1]
        if self.read_blob is None:
            raise Stop("no blob reader")
        return self.read_blob(blob_id)

    def extract(self, blob_id, data):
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

    def body(self, path, blob_id, data):
        key = (blob_id if isinstance(blob_id, str) else hashlib.sha1(data).hexdigest(), path.casefold())
        if key not in self.text_cache:
            kind, text = classify_bytes(self.lists, path, data)
            self.text_cache[key] = (kind, text)
        return self.text_cache[key]

    def transform_tree(self, entries, when, author, parent_short, parent_files=None):
        """entries: path -> (blob_id, mode). Returns (path -> (bytes, mode), pairs).

        parent_files maps a final path to the rewritten text of the first parent.
        """
        parent_files = parent_files or {}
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
        finished, pairs = finish_paths(self.lists, items)
        paths = set(finished)
        rendered = {}
        index = build_path_index(paths)
        for path, (blob_id, mode) in finished.items():
            data = self.load(blob_id)
            if mode.startswith("120"):
                rendered[path] = (data, mode)
                continue
            kind, text = self.body(path, blob_id, data)
            if kind == "binary":
                rendered[path] = (data, mode)
                continue
            if "INCLUDE" in text or "REQUIRE" in text or 'S" ' in text:
                text = rewrite_includes(text, paths, index)
            if "$Date$" in text or "$Revision$" in text or "$Id$" in text:
                text = expand_rcs(
                    text, path, when, author, parent_short, parent_files.get(path, ""),
                )
            rendered[path] = (text.encode("utf-8"), mode)
        return rendered, pairs


def tree_message(message, pairs):
    return rewrite_message(message, pairs)


def stamp_from(author_date):
    return author_stamp(author_date)
