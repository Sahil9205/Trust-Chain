"""Search the held-out decisions in the audit log for the illustration pair. The same as
`python -m app.cli wow-pair`.

Prints which criteria the best candidate meets. When no pair meets all of them it says
so and why; the criteria are not relaxed.

Run from `backend/` with the project's virtual environment, after the experiment.
"""

import sys

from app.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["wow-pair", *sys.argv[1:]]))
