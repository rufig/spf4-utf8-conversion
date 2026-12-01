# Agents

This repository builds a UTF-8 mirror of [rufig/spf](https://github.com/rufig/spf). The source repository is read and never modified.

- [docs/requirements.md](docs/requirements.md) — the rules.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — how `rewrite/` applies those rules.

The rewritten clone defaults to `/tmp/spf4-utf8`. Test scratch defaults to `/tmp/spf4-utf8.test`. Classify `master` before rewriting history. `git-filter-repo` writes only to the fresh clone, with both `--source` and `--target` set to that clone.

```
python3 rewrite/classify_blobs.py
python3 rewrite/rewrite_history.py
python3 rewrite/check_fixtures.py
python3 rewrite/import_forward.py
```
