"""Explicit test-only entrypoint; never set this flag for a normal private beta."""
import os

from private_photo_smoke import main

if __name__ == "__main__":
    if os.environ.get("PRIVATE_PHOTO_ERASURE_FIXTURE_SMOKE") != "true":
        raise SystemExit("Explicit isolated fixture-mode approval is required")
    main(erasure_fixture=True)
