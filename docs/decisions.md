# Decisions

Newest last. Where a decision differs from the build guide, the decision wins.

## Phase 0

1. **The repository is treated as public.** It holds an edited build guide and no personal
   information. The full guide and the assistant's real instructions stay outside Git, because
   making a repository public also publishes its history.
2. **The time zone is a setting** (`PAGE_TIMEZONE`, default UTC), so the owner's location is not in
   the code.
3. **`page migrate` is a separate command.** The guide lists only doctor, backup and restore.
   Creating or changing the database is explicit, so a backup can be taken first, and the doctor
   stays read-only.
4. **All pending migrations run in one transaction.** A failure leaves the database as it was.
5. **Commands use `argparse`,** and Pydantic is the only runtime dependency.
6. **Settings come only from the environment.** P.A.G.E does not read `.env` files itself, because
   systemd already does.
7. **The log formatter drops message text.** Privacy does not depend on every caller being careful.
8. **Backups are not encrypted yet.** Decide on encryption and an off-server copy before real data
   exists.

## Findings for later phases (checked December 2026)

- **MCP Python SDK:** version 2 is current. `FastMCP` is now `MCPServer`, and older examples fail.
- **Approvals:** the official Discord plugin relays permission prompts. The message shows only the
  tool name until "See more" is pressed, so give each risky action its own clearly named tool, and
  pass the affected text as an argument.
- **Attachments:** the plugin's reply tool can attach almost any file the service user can read.
  Permission rules in settings files cannot filter MCP tool arguments, so block attachments with a
  hook.
- **Claude Code auto memory** writes notes without approval. Turn it off for the brain.
- **Channels need feature flags.** Do not set `DISABLE_TELEMETRY` or
  `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` for the brain.
