"""Grades quality answers, which includes running model-written code.

Runs in its own container with no network, no keys and no router files. It
reads answers the keeper drops in GRADE_IN and writes scores to GRADE_OUT.
"""
import json
import os
import sys
import time
from pathlib import Path

import quality_battery

GRADE_IN = Path(os.environ.get('GRADE_IN', '/grade-in'))
GRADE_OUT = Path(os.environ.get('GRADE_OUT', '/grade-out'))


def grade_pending() -> int:
    done = 0
    for old in GRADE_OUT.glob('*.json'):
        if not (GRADE_IN / old.name).exists():
            old.unlink(missing_ok=True)
    for source in sorted(GRADE_IN.glob('*.json')):
        target = GRADE_OUT / source.name
        if target.exists():
            continue
        try:
            graded = quality_battery.grade_report(json.loads(source.read_text()), [])
        except Exception as error:  # one bad file must not stop the rest
            graded = {'error': type(error).__name__}
        temporary = target.with_suffix('.tmp')
        temporary.write_text(json.dumps(graded))
        os.replace(temporary, target)
        done += 1
    return done


if __name__ == '__main__':
    if Path('/app/state/keys').exists() or Path('/run/provider-keys').exists():
        sys.exit('refusing to run model-written code where router keys are mounted')
    while True:
        grade_pending()
        time.sleep(5)
