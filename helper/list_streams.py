#!/usr/bin/env python3
"""List every Redis stream this service publishes, with its cadence and payload.

The stream table is the contract with every consumer, and it is the part of the
documentation most likely to drift -- a stream was renamed once while the table still named
the old one. So it is not written by hand: the name, the cadence and the cap are read off
the job module that owns the stream, and the payload description is read from the ``PAYLOAD``
constant that sits beside the code producing it.

``generate_markdown`` returns the body `helper/gendocs.py` injects into `docs/notes.md`;
running this module prints the same body to stdout.
"""

import os
import sys
import types

import schedule

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

import monitor

#: What a job module must declare. `helper/gendocs.py` refuses to generate documentation for
#: a module under `jobs/` that is missing any of them, because a stream nobody can describe
#: is a stream a consumer has to read the source to use.
REQUIRED_ATTRIBUTES = ("STREAM", "MAXLEN", "PAYLOAD", "cadence", "collect")


#: `schedule` names its units in the plural; the table wants them short.
UNIT_ABBREVIATIONS = {"seconds": "s", "minutes": "min", "hours": "h", "days": "d"}


def describe_cadence(job: types.ModuleType) -> str:
    """The job's own cadence, read off the ``schedule`` job it builds rather than restated."""
    entry = job.cadence(schedule.Scheduler())
    cadence = f"{entry.interval} {UNIT_ABBREVIATIONS.get(entry.unit, entry.unit)}"
    if entry.at_time is not None:
        return f"{cadence}, at {entry.at_time.strftime(':%M')}"
    return cadence


def missing_attributes(job: types.ModuleType) -> list[str]:
    """Which parts of the job contract ``job`` fails to declare."""
    return [name for name in REQUIRED_ATTRIBUTES if not hasattr(job, name)]


def incomplete_jobs() -> list[str]:
    """Every job module that does not declare the whole contract."""
    return [
        f"{job.__name__.replace('.', '/')}.py: no {', '.join(missing_attributes(job))}"
        for job in monitor.JOBS
        if missing_attributes(job)
    ]


def generate_markdown() -> str:
    """Return the markdown body for the STREAMS block in `docs/notes.md`."""
    lines = ["| Stream | Cadence | Entries kept | Payload |", "|---|---|---|---|"]
    for job in sorted(monitor.JOBS, key=lambda job: job.STREAM):
        lines.append(
            f"| `{job.STREAM}` | {describe_cadence(job)} | {job.MAXLEN:,} | {job.PAYLOAD} |"
        )
    return "\n".join(lines)


def main() -> int:
    problems = incomplete_jobs()
    if problems:
        print("Job modules that do not declare the full contract:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        print("See jobs/README.md.", file=sys.stderr)
        return 1
    print(generate_markdown())
    return 0


if __name__ == "__main__":
    sys.exit(main())
