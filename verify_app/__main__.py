import asyncio
import os
import sys

from .config import Settings


def main() -> None:
    if sys.argv[1:] == ["--version"]:
        print("Verify 3.1.0")
        return
    try:
        config = Settings()
    except ValueError as exc:
        print("Verify startup error", exc, file=sys.stderr)
        raise SystemExit(1) from None
    from .application import application
    from .mcp.server import create_server
    from .mcp.stdio import serve

    with application(config, lock_path=os.getenv("VERIFY_JOB_LOCK")) as store:
        asyncio.run(serve(create_server(store)))


if __name__ == "__main__":
    main()
