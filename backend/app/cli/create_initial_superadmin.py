import argparse
import asyncio
import sys
from collections.abc import Sequence

from app.services.initial_superadmin_service import (
    InitialSuperadminBootstrapError,
    initial_superadmin_service,
)
from app.services.player_search import InvalidDisplayNameError


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create the first Gambit SUPERADMIN in a new database.",
    )
    parser.add_argument("--telegram-id", required=True, type=int)
    parser.add_argument("--display-name", required=True)
    return parser


async def _run(telegram_id: int, display_name: str) -> int:
    try:
        result = await initial_superadmin_service.bootstrap(
            telegram_id=telegram_id,
            display_name=display_name,
        )
    except (InitialSuperadminBootstrapError, InvalidDisplayNameError) as exc:
        print(f"Initial SUPERADMIN bootstrap refused: {exc}", file=sys.stderr)
        return 1

    action = "created" if result.created else "already initialized"
    print(
        f"Initial SUPERADMIN {action}: "
        f"user_id={result.user.id} telegram_id={result.user.telegram_id}"
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    return asyncio.run(_run(args.telegram_id, args.display_name))


if __name__ == "__main__":
    raise SystemExit(main())
