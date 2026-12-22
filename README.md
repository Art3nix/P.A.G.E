# P.A.G.E

Personal Assistant Generally Essential: a single-user assistant with its own core and data, and
replaceable interfaces.

**Status:** Phase 0, the foundation. It has no assistant features yet.

## Try it

Needs Linux and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run page migrate    # create the database
uv run page doctor     # check that everything is healthy
```

Settings are environment variables, listed in [.env.example](.env.example).

## Documents

- [Architecture](docs/architecture.md): what each part does, how it is used and how it connects
- [Build guide](docs/BUILD_GUIDE.md): what is being built, and in which order
- [Decisions](docs/decisions.md): choices made since the guide
- [Runbook](docs/runbook.md): setup, backup, restore and problems
- [CLAUDE.md](CLAUDE.md): rules for anyone, human or not, changing the code
