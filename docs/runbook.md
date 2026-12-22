# Runbook

Run these as the user that owns the data. The database is `page.sqlite3` in `PAGE_DATA_DIR`, which
defaults to `~/.local/share/page`.

## Set up or update

```sh
uv sync --locked --no-dev
uv run --no-dev page backup /path/to/backups   # skip on first setup
uv run --no-dev page migrate
uv run --no-dev page doctor
```

`doctor` changes nothing. It exits with 1 if any check fails, and says what to do.

## Back up

```sh
page backup /path/to/backups
```

This is safe while P.A.G.E is running. Do not copy `page.sqlite3` by hand: recent writes can be in a
separate `-wal` file. Backups contain private data and are not encrypted.

## Restore

1. Stop everything that uses the database.
2. Move `page.sqlite3`, `page.sqlite3-wal` and `page.sqlite3-shm` out of the data folder, keeping them
   together. `restore` refuses to overwrite them.
3. Run `page restore /path/to/backups/page-<time>.sqlite3`.
4. Run `page migrate`, then `page doctor`.

To rehearse, set `PAGE_DATA_DIR` to an empty folder and restore there.

## Problems

| Message | Meaning |
| --- | --- |
| There is no database yet | Run `page migrate`, and check `PAGE_DATA_DIR` |
| The database is busy | Another process held the write lock for 10 seconds. Nothing was saved |
| Migration ... was edited after it was applied | Restore the original file from Git and add a new one |
| The database has a newer version | The code is older than the data. Update the code |

Logs go to stderr as one JSON object per line, without any private text.
