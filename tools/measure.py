"""api/questions/measure.py for an app that was started without Docker (make start-local)."""

import os
import sys

from tools.start_local import address, read_settings

if __name__ == "__main__":
    os.environ |= read_settings()
    os.environ["DATABASE_URL"] = f"postgresql+psycopg://{address('citecast_api')}"
    from api.questions.measure import main

    sys.exit(main())
