"""The engine in `stacklets/agent/familiar/` imports no famstack code.

The adapter in `bot/` connects the engine to the stack: it fills the
engine's ports and imports the framework. The engine imports only its own
modules, the standard library and four packages. It then works with any
adapter, and its tests need no stack (ADR-025). `typing_extensions` stays
because the stack supports Python 3.11, which has no `typing.override`.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

from .paths import FAMILIAR

ENGINE = FAMILIAR / "familiar"
# The packages the engine may import besides the standard library.
PACKAGES = {"openai", "yaml", "PIL", "typing_extensions"}


def foreign_imports(engine: Path) -> list[str]:
    """Each import under `engine` that reaches outside it, as `<file>:<line> <name>`.

    A relative import is the engine's own while it stays inside `engine`. An
    absolute one must name the standard library or one of `PACKAGES`.
    """
    found = []
    for path in sorted(engine.rglob("*.py")):
        depth = len(path.relative_to(engine).parts)  # 1 for a file at the engine's root
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level:
                names = [] if node.level <= depth else [f"{'.' * node.level}{node.module or ''}"]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            else:
                continue
            found += [f"{path.relative_to(engine)}:{node.lineno} {name}" for name in names
                      if not _allowed(name)]
    return found


def _allowed(name: str) -> bool:
    top = name.split(".")[0]
    return bool(top) and (top in sys.stdlib_module_names or top in PACKAGES)


def test_the_engine_imports_only_itself_the_standard_library_and_four_packages():
    assert foreign_imports(ENGINE) == []


def test_an_engine_file_that_imports_the_stack_or_the_adapter_is_named(tmp_path):
    engine = tmp_path / "familiar"
    (engine / "kernel").mkdir(parents=True)
    (engine / "kernel" / "clock.py").write_text("import time\nfrom . import types\n")
    (engine / "kernel" / "stacky.py").write_text("from stack.ai.client import LLM\n")
    (engine / "kernel" / "adapter.py").write_text("from ...bot import wiring\n")

    assert foreign_imports(engine) == ["kernel/adapter.py:1 ...bot",
                                       "kernel/stacky.py:1 stack.ai.client"]
