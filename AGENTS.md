# Agents

This repository builds a UTF-8 mirror of [rufig/spf](https://github.com/rufig/spf). The source repository is read and never modified.

- [docs/requirements.md](docs/requirements.md) — the rules.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — how `rewrite/` applies those rules.

The rewritten clone defaults to `/tmp/spf4-utf8`. Test scratch defaults to `/tmp/spf4-utf8.test`. Classify `master`, then rewrite history. The rewrite writes `.git/spf4-utf8/ever-added-paths.txt` on the fresh clone before `git-filter-repo` runs. `git-filter-repo` writes only to the fresh clone, with both `--source` and `--target` set to that clone.

```
python3 rewrite/classify_blobs.py
python3 rewrite/cache_blobs.py
python3 rewrite/rewrite_history.py
python3 rewrite/check_fixtures.py
python3 rewrite/import_forward.py
```

`rewrite/test_extraction.py` converts `/tmp/spf4-extraction.orig/` into `/tmp/spf4-extraction.utf8/` and checks the result. A later run leaves that target in place and only checks it. `--force`, when the target already has `.git`, renames `master` to `backup.YYYY-MM-DD.hhhhhhh` and rewrites a new `master` in that repository, leaving other files in place. `--verbose` prints each git command before it runs, and after every 500 commits prints a local timestamp and the number of processed commits, dropped commits, files in the source tree, and blobs. `rewrite_history.py` accepts the same two options.

```
python3 rewrite/test_extraction.py --force
```
