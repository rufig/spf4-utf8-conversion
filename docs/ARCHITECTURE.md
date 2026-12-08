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

`Engine.apply_delta` is the only place a commit is rewritten. It receives that commit's added, changed, and removed source paths, the carried source tree, and the carried target tree, plus the author date, the author name, the source commit id, and the rewritten text of the first parent. It returns the updated target, the files whose bytes or mode differ, and the stored paths to delete.

`rewrite_history.py` and `import_forward.py` both call it. The root commit's change list is every file, so that commit normalizes the whole tree once. A later commit normalizes its own delta, plus source paths recorded by a dropped parent. Files outside that set stay in the carried target and are not decoded again.

The path stage normalizes each added, changed, or removed source path: prefix moves, removals, archive unpack, directory and file renames, then a stop when two of those names, or one of them and a file already in the target, would land on one path. A removed path is normalized so the deletion finds the stored file, and that step reads no body. Removing a file whose directory a prefix move or `directory-renames.txt` renames stops when the stored file is already in the target and the origin path differs from that stored path by more than letter case. A removal whose stored path differs only in letter case deletes that file: `devel/~mak/LIB/KEY/ACCEPT.F` deletes `devel/~mak/lib/key/accept.f`. A prefix move stores `devel/~mak/LIB/WIN32FOR/foo.txt` at `devel/~mak/Win32For/foo.txt` again only when this commit modifies that origin file and `devel/~mak/WIN32FOR/foo.txt` is absent from the origin tree and from this commit. Content runs on added, changed, and newly stored paths. Decoding is cached by source blob id and path, and the cache stores the text before include operands and RCS keywords are expanded. Those two edits depend on the commit, so the same source blob can expand differently in two commits. An include operand is a path written as its own word, which also covers a `REQUIRE` path, an `INCLUDE` path, and the text of any `S"` string. After the prefix move and any explicit rename, it is matched, ignoring letter case, against every path this rewrite stores. The list is `.git/spf4-utf8/ever-added-paths.txt` on the fresh clone. When the path is in that list, the operand is written with the list's spelling, including in a commit where the file is not yet present. Otherwise the operand stays as written. A bare name stays one segment.

Symlinks are copied unchanged. A binary classification is copied unchanged. Text is decoded, then declarations and line endings are applied, then include operands, then every bare `$Date$`, `$Revision$`, and `$Id$`. A fresh `$Revision$` and a fresh `$Id$` are `since-` plus the 7-digit source commit id. A keyword whose rewritten parent already has an expansion reuses that parent's first value. The parent text is keyed by the stored path. A rename finds none at the new path, so each bare keyword is expanded fresh and `$Id$` names the new path. An already expanded keyword stays.

The commit message is decoded in the same call's follow-up. A path named in the message uses the same lookup as an include operand. A path that was stored is written with that spelling: `LIB\EXT\CASE.F` becomes `lib/ext/case.f`. A path that was never stored stays as written. Author name, author email, author date, and committer date are left as they arrived.

## Why the rewrite is a commit callback

The transform needs the commit. The final path set, whether a destination path already exists, the author date, and the rewritten first parent are all properties of that commit. A blob callback runs once per blob id, so it cannot vary those by commit. `git-filter-repo --replace-text` also skips a NUL in the first 8KB, so it cannot be the only transform.

The driver registers a blob callback and a commit callback. The blob callback retains each exported blob's bytes, keyed by its original id and by the mark later file changes carry, and leaves those bytes unchanged. The commit callback is the transform. It resolves a file-change mark to that original id, then reads the saved bytes. It edits `commit.message` as bytes. It does not register a message callback. `--preserve-commit-hashes` keeps hashes in messages until that decoder runs.

Parents are processed first. The callback records the source hash of each commit as it is seen, and resolves the first parent through any commit that was dropped. At the start of the callback, `commit.file_changes` is still the source delta. The callback reads that list, then replaces it with the difference between the rewritten first parent's tree and the desired tree: one `M` for a stored path whose mode or bytes differ, including a path this commit adds, and one `D` for a stored path that is gone. A later commit does not run `git ls-tree` over the source tree. The carried target records each stored path's mode, content id, and origin blob. The carried source paths are kept beside that record, including for a dropped commit, so the next delta is applied to the source parent while the target is the kept ancestor. A dropped commit records each source path whose blob differs from the origin on that ancestor. The next commit transforms those paths again. An unchanged file outside that set is not compared. Output bytes are inserted once per content hash, with `RepoFilter.insert` on a `Blob`, and later changes reuse that mark.

When the desired tree equals the first parent's desired tree and the commit is not a merge, the callback sets `file_changes` to an empty list. `--prune-empty=always` drops that commit. `git-filter-repo` records a dropped commit as forty zero bytes. After the run, the driver rewrites those map lines so the source id points at the kept ancestor. A tag that pointed at the dropped commit moves with that mapping. A merge uses the first parent for the parent stamp and is not dropped by the empty-tree comparison.

The desired tree of each kept source commit is stored under the test directory, as `mode`, content id, origin blob, and path. The source paths of every commit, including a dropped one, are stored beside that file. Scratch written by an older run is removed at the start of a rewrite. The same output blob is not streamed again on every commit.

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

An archive at the tip with no line stops. An archive absent from the tip with no line is removed. A `.exe` or `.dll` on neither executable list stops until its path is appended, and is then deleted. An all-caps directory component on neither directory list stops.

## Classify, then rewrite

`classify_blobs.py` walks every unique blob on `master` from `git log --raw`. It skips an empty blob, a removal-list path, an executable, and an archive, and classifies the rest with the same function the transform uses. It writes `classify-stops.txt` in the directory beside the target, `{target}.maps`. The history rewrite starts after that report is empty, or after each remaining line is an accepted stop. The classifier does not guess a charset.

`cache_blobs.py` records the charset of each blob's bytes in `{target}.maps/encoding.txt`. One line is the blob id, a tab, and the charset: `ascii`, `utf-8`, `cp1251`, `cp866`, `koi8-r`, `utf-16`, `cp1252`, `binary`, or `mixed`. `binary` is a magic prefix. `mixed` is a CP866 comment inside bytes that `enca` does not name as one charset: the `xml.f` sentence, or either `wfunc.f` comment. The line does not store a path. A blob id already in the file is kept and is not detected again. A blob that still has no charset is listed by id in `{target}.maps/unknown-encoding.txt`, and the command exits non-zero when that file is not empty. The history rewrite does not read these files. Path overrides and binary extensions still apply when a commit is rewritten.

`rewrite_history.py` then:

1. Clones `master` with `git clone --no-local --branch master --single-branch` into the target directory. The default is `/tmp/spf4-utf8` (`SPF_REWRITE_DEST`). An existing target is refused. When the target already has a `.git` directory, `--force` renames `master` to `backup.YYYY-MM-DD.hhhhhhh` (that tip's UTC committer date and its 7-digit id), fetches source `master` into the same repository, and `git-filter-repo --force` writes the rewritten `master` beside that backup branch. Files outside `.git` stay in place. The source `HEAD` is not used, so a detached checkout of the source is left behind. The clone's git directory must be neither this repository nor the source repository.
2. Deletes branches other than `master` and `backup.*`, and tags whose commits are not ancestors of `master`.
3. Lists every added path on that clone with `git log --raw --diff-filter=A` and writes `.git/spf4-utf8/ever-added-paths.txt`. The scan reads path names and the blob id already on the log line. It skips an empty blob, a removal-list path, an `.exe` or `.dll`, and an archive. Each remaining path is stored with the path rules, and two source paths that land on one stored path contribute that path once. An all-caps directory that is not in `directory-stay.txt` and not covered by `directory-renames.txt` stops the scan before any commit is rewritten.
4. Runs `git-filter-repo` with `--source` and `--target` both set to that clone, plus `--force`, `--quiet`, `--prune-empty=always`, and `--preserve-commit-hashes`. Passing both directories keeps the write on the clone. A forced rewrite of an existing repository also passes `--refs` for `master` and the kept tags, so `backup.*` is not rewritten. If that run removes the added-path file, the driver writes it again from the same list.
5. On success, copies `.git/filter-repo/commit-map` to `{target}.maps/commit-map` and applies the drop rewrite. Each line is `source-id mirror-id`. It also writes `{target}.maps/blob-reads.txt`: how many source blobs the root commit loaded, how many one-file commits loaded a blob, the largest of those loads, how many commits were dropped, and a problem line when a commit loaded a blob outside its delta. `test_extraction.py` reads that file and fails when a problem line is present. The default target `/tmp/spf4-utf8` therefore keeps these files in `/tmp/spf4-utf8.maps`.
6. On a stop, exits non-zero. The partial clone is not the mirror.

## Checks

`check_fixtures.py` reads the source repository and, when the clone and `{target}.maps/commit-map` exist, the rewritten clone. It looks up source commits through the map. It also transforms the source tip in memory and checks that tree. A missing mirror is a failure. A check that depends on a blob the classifier has not accepted is skipped with a named reason, and the exit status stays non-zero until that reason is gone.

## Forward import

`import_forward.py` reads the commit map and `.git/spf4-utf8/ever-added-paths.txt` from the mirror. It does not scan the source again. A dirty index or a dirty work tree stops the command before it changes the mirror. Untracked files do not. No option overrides that stop. The cursor is the source id whose map line names the rewritten `master` tip. That line is not required to be the last line of the map. When several source ids share that mirror id, the last of those lines is the cursor. If that source commit is not an ancestor of source `master`, the command stops. The source history was rewritten and diverges from the mirror. `--force` recovers that case. The diverged tip is saved as `backup.YYYY-MM-DD.hhhhhhh`, from its UTC committer date and its 7-digit id. `master` is reset to the newest first-parent ancestor whose map still names a source commit on source `master`. When `master` is checked out, `git read-tree --reset -u` moves the index and work tree to that commit. The import uses the source commit mapped to it as the cursor. A dirty checkout still stops. No converging ancestor is still an error. Otherwise `git rev-list --reverse cursor..master` on the source is the set to import. For each source commit it takes the diff against the source parent, normalizes that delta, and checks it against the mirror tree. Clean paths are copied from the mirror parent with `git read-tree` into a temporary index. Changed paths are written with `git hash-object` and `git update-index`, then `git write-tree` and `git commit-tree`. That temporary index is removed and does not replace the checkout. Both dates are copied from the source commit. When `master` is checked out, `git read-tree -m -u` fast-forwards the index and work tree from the previous tip onto the new commit, so the changed files leave the index at the new blobs. `git update-ref` moves `master`, and the new pair is appended to the map. A stop leaves `master` at the last successful import. `SPF_IMPORT_LIMIT` caps how many commits one run writes.

Reads of the source go through the read-only git helper. Writes go through the helper that refuses the source path.

## Later

Publishing the new history is a separate decision after the checks pass. The reverse importer stays a later phase.
