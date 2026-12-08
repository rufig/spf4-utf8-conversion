# spf4-utf8-conversion

This tool rewrites the history of [rufig/spf](https://github.com/rufig/spf) into a UTF-8 mirror. Text files become UTF-8 with LF line endings, selected archives are unpacked, and selected binaries are removed. The source repository is only read. The rewrite covers `master`.

The result is a new history, written by default to `/tmp/spf4-utf8`. Decisions that the rewrite must not guess, such as a path's charset or a rename, are recorded under `rewrite/lists/`. When a commit needs a decision that is not recorded, the run stops and names the path.

Python is the language because the rewrite is performed by [git-filter-repo](https://github.com/newren/git-filter-repo), which is a Python program. This tool imports that module and supplies the blob and commit callbacks. Encoding detection uses `enca`, with `iconv` for Shift_JIS and `unrar` for the archives that are unpacked.

The rules are in [docs/requirements.md](docs/requirements.md). How the programs apply them is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

```
python3 rewrite/rewrite_history.py
```

`--force`, when the target already has `.git`, renames `master` to `backup.YYYY-MM-DD.hhhhhhh` and rewrites a new `master` in that repository, leaving other files in place. `--verbose` prints each git command, and after every 500 commits prints a local timestamp and the number of processed commits, dropped commits, files in the source tree, and blobs.
