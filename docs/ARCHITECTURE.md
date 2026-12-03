# Architecture of the UTF-8 mirror tools

The rules are in [requirements.md](requirements.md). This document is how the programs in `rewrite/` apply those rules. The reverse importer is a later program and is not built here.

## Layout

```
pyproject.toml          git-filter-repo==2.47.0
rewrite/
  lists/                the recorded decisions, one file per kind
  spf_rewrite/          the library both drivers call
  classify_blobs.py     inventory of master blobs, no history write
  rewrite_history.py    one full rewrite of master
  check_fixtures.py     the checks in the requirements
  import_forward.py     commits newer than the mapped tip
```

`spf_rewrite.rules` loads the lists and applies path rules. `spf_rewrite.text` classifies bytes, decodes them, and edits text. `spf_rewrite.transform.Engine` runs both on one source tree. `spf_rewrite.sourceguard` refuses any write whose path is the source repository.

`git-filter-repo` is the declared dependency. The history driver imports the installed module. When that import fails, it uses `rewrite/third_party/git_filter_repo.py`, and downloads the pinned wheel from PyPI when that file is absent. The downloaded file is gitignored. `enca`, `iconv` (including `SJIS-WIN`), and `unrar` are external programs.

## One transform, two drivers

`Engine.transform_tree` is the only place a tree is rewritten. It receives the full source tree of one commit, as path, blob id, and mode, plus the author date, the author name, the rewritten first-parent stamp, and the rewritten text of the first parent. It returns the desired tree and the rename pairs for that commit.

`rewrite_history.py` and `import_forward.py` both call it. A later source commit is transformed the same way as a commit inside the history rewrite, over the whole tree of that commit.

The path stage runs first, on the whole tree: prefix moves, removals, archive unpack, directory and file renames, then a stop when two files would land on one path. Content runs on each surviving file. Decoding is cached by source blob id and path, and the cache stores the text before include operands and RCS keywords are expanded. Those two edits depend on the commit, so the same source blob can expand differently in two commits. `case-spelling.txt` is fixed from the source tip. A path that no other list decides takes a matching file line, or a matching directory prefix, from that list. Include spelling uses the same list. An operand keeps its path segments. A relative operand that matches a listed path takes that stored spelling, whether or not the file is in this commit. A bare name stays as written.

Symlinks are copied unchanged. A binary classification is copied unchanged. Text is decoded, then declarations and line endings are applied, then include operands, then every bare `$Date$`, `$Revision$`, and `$Id$`. A keyword whose rewritten parent already has an expansion reuses that parent's first value. The parent text is keyed by the stored path. A rename finds none at the new path, so each bare keyword is expanded fresh and `$Id$` names the new path. An already expanded keyword stays.

The commit message is decoded in the same call's follow-up, then the rename pairs from that tree are applied to it. Author name, author email, author date, and committer date are left as they arrived.

## Why the rewrite is a commit callback

The transform needs the commit. The final path set, whether a destination path already exists, the author date, and the rewritten first parent are all properties of that commit. A blob callback runs once per blob id, so it cannot vary those by commit. `git-filter-repo --replace-text` also skips a NUL in the first 8KB, so it cannot be the only transform.

The driver registers one commit callback. It edits `commit.message` as bytes inside that callback. It does not register a blob callback or a message callback. `--preserve-commit-hashes` keeps hashes in messages until that decoder runs.

Parents are processed first. The callback records the source hash of each commit as it is seen, and resolves the first parent through any commit that was dropped. It reads the full source tree with `git ls-tree -r` of `commit.original_id`. It then replaces `commit.file_changes` with the difference between the rewritten first parent's tree and the desired tree: one `M` for a path whose mode or bytes changed, one `D` for a path that is gone. The root commit emits every file as an add. Output bytes are inserted once per content hash, with `RepoFilter.insert` on a `Blob`, and later changes reuse that mark.

When the desired tree equals the first parent's desired tree and the commit is not a merge, the callback sets `file_changes` to an empty list. `--prune-empty=always` drops that commit. `git-filter-repo` records a dropped commit as forty zero bytes. After the run, the driver rewrites those map lines so the source id points at the kept ancestor. A tag that pointed at the dropped commit moves with that mapping. A merge uses the first parent for the parent stamp and is not dropped by the empty-tree comparison.

The desired tree of each source commit is stored under the test directory, as `mode`, content hash, and path. That file is how the next commit diffs against its parent. The same output blob is not streamed again on every commit.

## Lists and a stop

The files in `rewrite/lists/` are the record of decisions already made. A line that carries more than one field separates those fields with a tab. That is `encoding-override.txt` (path, charset), `explicit-renames.txt` and `directory-renames.txt` (old path, new path), and `archives.txt` (path, `remove` or `unpack`, and the unpack destination when the action is `unpack`). The other lists are one path per line. Each stop names the path and the choice that is missing. Updating a list can change an earlier tree, so a stop discards the clone that was being rewritten. The next run is a fresh clone and a full pass.

| File | What a line decides |
| --- | --- |
| `remove.txt` | Paths removed from every commit where they appear |
| `exe-dll-tip.txt`, `exe-dll-history.txt` | `.exe` and `.dll` paths that are deleted after they are listed |
| `archives.txt` | `remove` or `unpack`, and the destination of an unpack |
| `encoding-override.txt` | Charset that wins over `enca` for that path |
| `binary.txt` | Paths copied unchanged |
| `explicit-renames.txt` | One old path and its new path |
| `directory-renames.txt`, `directory-stay.txt` | Directory prefixes that change, and all-caps directory paths that stay |
| `frozen-names.txt` | Paths whose spelling is left as stored |
| `case-spelling.txt` | Stored spelling of a file, or of a directory prefix, when no other list decides the path. The same lines spell include operands. A directory line ends with `/`. The first line is `# tip` and the source tip hash |

An archive at the tip with no line stops. An archive absent from the tip with no line is removed. A `.exe` or `.dll` on neither executable list stops until its path is appended, and is then deleted. An all-caps directory component on neither directory list stops.

## Classify, then rewrite

`scan_case.py` reads the source tip, not the extraction slice, and compares include operands with the stored paths. `python3 rewrite/scan_case.py --check` stops when `case-spelling.txt` disagrees. Without `--check` it writes the list. The history rewrite loads the committed list and does not scan again.

`classify_blobs.py` walks every unique blob on `master` from `git log --raw`. It skips an empty blob, a removal-list path, an executable, and an archive, and classifies the rest with the same function the transform uses. It writes `classify-stops.txt` in the directory beside the target, `{target}.maps`. The history rewrite starts after that report is empty, or after each remaining line is an accepted stop. The classifier does not guess a charset.

`rewrite_history.py` then:

1. Clones the source with `git clone --no-local` into the target directory. The default is `/tmp/spf4-utf8` (`SPF_REWRITE_DEST`). An existing target is refused. The clone's git directory must be neither this repository nor the source repository.
2. Deletes branches other than `master`, and tags whose commits are not ancestors of `master`.
3. Runs `git-filter-repo` with `--source` and `--target` both set to that clone, plus `--force`, `--quiet`, `--prune-empty=always`, and `--preserve-commit-hashes`. Passing both directories keeps the write on the clone.
4. On success, copies `.git/filter-repo/commit-map` to `{target}.maps/commit-map` and applies the drop rewrite. Each line is `source-id mirror-id`. The default target `/tmp/spf4-utf8` therefore keeps its map in `/tmp/spf4-utf8.maps`.
5. On a stop, exits non-zero. The partial clone is not the mirror.

Per-commit tree files and the classifier's blob list go to `/tmp/spf4-utf8.test` (`SPF_TEST_DIR`).

## Checks

`check_fixtures.py` reads the source repository and, when the clone and `{target}.maps/commit-map` exist, the rewritten clone. It looks up source commits through the map. It also transforms the source tip in memory and checks that tree. A missing mirror is a failure. A check that depends on a blob the classifier has not accepted is skipped with a named reason, and the exit status stays non-zero until that reason is gone.

## Forward import

`import_forward.py` reads the commit map. The cursor is the source id of the rewritten `master` tip. `git rev-list --reverse cursor..master` on the source is the set to import. For each source commit it loads that commit's full tree, calls `transform_tree` with the rewritten parent from the map, and writes the result with `git hash-object`, a temporary index, `git write-tree`, and `git commit-tree`. Both dates are copied from the source commit. `git update-ref` moves `master`, and the new pair is appended to the map. A stop leaves `master` at the last successful import. `SPF_IMPORT_LIMIT` caps how many commits one run writes.

Reads of the source go through the read-only git helper. Writes go through the helper that refuses the source path.

## Later

Publishing the new history is a separate decision after the checks pass. The reverse importer stays a later phase.
