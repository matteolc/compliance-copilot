"""Apply the migrations an existing database has not seen.

THE TRAP THIS CLOSES. `docker-compose.yml` mounts `migrations/` at
`/docker-entrypoint-initdb.d`, which Postgres runs **only when it initialises
an empty data directory**. So a genuinely cold start applies every file and
works; a database that already exists never sees a new one. Adding migration
011 and restarting the server produced `column "owner" of relation "run" does
not exist` — at the first INSERT, not at boot, so the app came up healthy and
failed on the first run anybody started.

Nothing in the repository applied a migration to a live database. The README
had no step for it, and `CLAUDE.md` said only that a change goes in a new
numbered file.

HOW IT KNOWS WHAT IS APPLIED. A `schema_migration` table, which earlier
databases do not have — so the first use against one has to be told whether
its schema is already current. `--baseline` records every file on disk as
applied without running any of them; without it, a database whose schema
predates this script is refused rather than guessed at. Guessing wrong in
either direction is bad in a different way: re-running 001 drops nothing but
errors loudly, while skipping a real migration fails at the first INSERT,
which is how this got written.
"""

import argparse
import asyncio
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app import db  # noqa: E402

MIGRATIONS = pathlib.Path(__file__).resolve().parents[1] / "migrations"

TRACKING = """
CREATE TABLE IF NOT EXISTS schema_migration (
    filename   TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--baseline", action="store_true",
        help="record every migration as applied WITHOUT running it. For a "
             "database created before this script existed, whose schema is "
             "already current because docker-entrypoint applied the files.",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    await db.init_pool()
    on_disk = sorted(p.name for p in MIGRATIONS.glob("*.sql"))

    async with db.pool().acquire() as conn:
        await conn.execute(TRACKING)
        applied = {
            row["filename"]
            for row in await conn.fetch("SELECT filename FROM schema_migration")
        }

        # Decided on whether any history is RECORDED, not on whether the
        # table exists. The first, refusing run creates the table, so keying
        # off its existence made the `--baseline` it told you to run skip its
        # own branch and try to apply 001 to a live schema.
        if args.baseline:
            await conn.executemany(
                "INSERT INTO schema_migration (filename) VALUES ($1) "
                "ON CONFLICT DO NOTHING",
                [(name,) for name in on_disk],
            )
            print(f"baselined {len(on_disk)} migration(s) as already applied")
            return 0

        if not applied and await conn.fetchval("SELECT to_regclass('clause')"):
            # A schema with no history. Which files it has already seen is
            # not knowable from here, and guessing is worse than asking.
            print(
                "This database has a schema but no migration history.\n"
                "If it is current (docker-entrypoint applied the files when\n"
                "the volume was created), record that once:\n\n"
                "    ./.venv/bin/python scripts/migrate.py --baseline\n",
                file=sys.stderr,
            )
            return 2
        pending = [name for name in on_disk if name not in applied]
        if not pending:
            print(f"up to date — {len(applied)} migration(s) applied")
            return 0

        print(f"{len(pending)} pending: {', '.join(pending)}")
        if args.dry_run:
            return 0

        for name in pending:
            # One transaction per file, so a failure leaves the ones before it
            # applied and recorded rather than half of everything.
            async with conn.transaction():
                await conn.execute((MIGRATIONS / name).read_text())
                await conn.execute(
                    "INSERT INTO schema_migration (filename) VALUES ($1)", name
                )
            print(f"  applied {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
