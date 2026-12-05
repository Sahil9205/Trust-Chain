"""Run the experiment end to end. The same as `python -m app.cli experiment`.

    python scripts/run_experiment.py            1,000 bootstrap resamples
    python scripts/run_experiment.py --fast     200, for development
    python scripts/run_experiment.py --reset    delete the existing audit log first

Run from `backend/` with the project's virtual environment.
"""

import sys

from app.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["experiment", *sys.argv[1:]]))
