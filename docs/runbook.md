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

`migrate` handles every module separately. If one fails, the message names it, the others are still
updated, and the exit code is 1.

`doctor` changes nothing. It exits with 1 if any check fails, and says what to do.

## Use the web page

```sh
page key    # shows the sign-in key
page web    # runs until stopped with Ctrl+C
```

Open `http://127.0.0.1:8765` and sign in. A browser stays signed in for 90 days. `page key --new`
followed by a restart of `page web` signs every browser out.

The page answers only on the machine it runs on. Never open its port to the internet. To use it under
another name, through a private network that forwards to this port, list that name in
`PAGE_WEB_HOSTS`.

## Modules

```sh
page module list
page module off focus    # keeps its data
page module on focus
page module purge focus --backup /path/to/backups    # deletes its data; cannot be undone
```

A running web page notices these changes by itself. After changing code, restart it. A purge needs
the module to be off or removed, makes a backup first, and asks you to type the name.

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
| ... needs a database update | A module has new migrations. Back up, then run `page migrate` |
| ... cannot start (SomeError) | That module's code is broken. The others work. Switch it off or fix it |
| Port ... is taken | `page web` is already running, or set another `PAGE_WEB_PORT` |
| The page says "Invalid host header" | Add the name in the address bar to `PAGE_WEB_HOSTS` |
| The database has a newer version | The code is older than the data. Update the code |

Logs go to stderr as one JSON object per line, without any private text.
