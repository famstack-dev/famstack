"""One case of the bench, played in a process of its own.

    python bench/case.py job.json seen.json

`bench/run` starts it in the test environment, with the model server in
`OPENAI_URL`, `OPENAI_KEY` and `AI_DEFAULT_MODEL`. It has its own process
because the home's settings live in the environment. Some modules read them
only once, when they are imported.

The job is a case as `case_format` reads it, with its `groceries` as
`{section: [items]}`. Its `design` names a module of `bench/designs/`, or is
null for the tools that the release ships.

The result is one object for each played turn, as `bench/playing.py` returns it:

- `asked` is the turn, with its dates filled in.
- `before` and `after` are the home's states, and `record` is the turn's record.
- `warnings` are what the agent logged, because the agent goes on when it
  cannot read the memory.
"""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from stack.stacklet_code import import_stacklets

# The home, which `playing` starts, imports the agent as the package `stacklets.agent`.
import_stacklets([Path(__file__).resolve().parents[1] / "stacklets"])

from bench.playing import played  # noqa: E402


def main() -> None:
    job, out = Path(sys.argv[1]), Path(sys.argv[2])
    with tempfile.TemporaryDirectory(prefix="bench-") as root:
        seen = asyncio.run(played(json.loads(job.read_text()), Path(root)))
    out.write_text(json.dumps(seen, ensure_ascii=False))


if __name__ == "__main__":
    main()
