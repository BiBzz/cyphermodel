"""Wait until every database of CYPHERMODEL_TEST_DATABASES answers over Bolt."""

import asyncio
import os
import sys
import time

from neo4j import AsyncGraphDatabase
from neo4j.exceptions import ServiceUnavailable

TIMEOUT_SECONDS = 180


async def wait(name: str, url: str) -> None:
    deadline = time.monotonic() + TIMEOUT_SECONDS
    async with AsyncGraphDatabase.driver(url) as driver:
        while True:
            try:
                await driver.verify_connectivity()
            except (ServiceUnavailable, OSError):
                if time.monotonic() > deadline:
                    sys.exit(f"{name} at {url} did not answer in {TIMEOUT_SECONDS}s")
                await asyncio.sleep(2)
            else:
                print(f"{name} is ready")
                return


async def main() -> None:
    items = os.environ.get("CYPHERMODEL_TEST_DATABASES", "").split(",")
    databases = [item.split("=", 1) for item in items if item]
    await asyncio.gather(*(wait(name, url) for name, url in databases))


if __name__ == "__main__":
    asyncio.run(main())
