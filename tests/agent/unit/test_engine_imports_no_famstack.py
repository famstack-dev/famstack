"""The engine in `stacklets/agent/familiar/` imports no famstack code and names no famstack.

The adapter in `bot/` connects the engine to the stack: it fills the
engine's ports and imports the framework. The engine imports only its own
modules, the standard library and four packages. It then works with any
adapter, and its tests need no stack (ADR-025). `typing_extensions` stays
because the stack supports Python 3.11, which has no `typing.override`.

The engine's code also holds no famstack name: not "famstack", and not
"stack", the name of its command tool. The adapter gives both names
(`Settings.tool`, `Settings.namespace`). Docstrings and comments may still
name them, because they only explain.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

from .paths import FAMILIAR

ENGINE = FAMILIAR / "familiar"
# The packages the engine may import besides the standard library.
PACKAGES = {"openai", "yaml", "PIL", "typing_extensions"}
# A famstack name in a string of the engine's code: the product, or its command tool.
FAMSTACK_NAME = re.compile(r"famstack|\bstack\b", re.IGNORECASE)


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


def famstack_names(engine: Path) -> list[str]:
    """Each string in the code under `engine` that names famstack, as `<file>:<line>`.

    A docstring does not count. A comment does not count either, because it is no string.
    """
    found = []
    for path in sorted(engine.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = {id(node.body[0].value) for node in ast.walk(tree)
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and node.body and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)}
        found += [f"{path.relative_to(engine)}:{node.lineno}" for node in ast.walk(tree)
                  if isinstance(node, ast.Constant) and isinstance(node.value, str)
                  and id(node) not in docs and FAMSTACK_NAME.search(node.value)]
    return sorted(set(found))


def test_the_engine_code_names_no_famstack():
    assert famstack_names(ENGINE) == []


def test_an_engine_file_that_names_famstack_or_its_tool_is_named(tmp_path):
    engine = tmp_path / "familiar"
    (engine / "loop").mkdir(parents=True)
    (engine / "loop" / "clean.py").write_text(
        '"""Runs a `stack memory find` line for famstack."""\n'
        "# the stack tool\n"
        'def run(tool):\n    """The `stack` tool."""\n    return tool + " memory find"\n')
    (engine / "loop" / "tool.py").write_text('NAME = "stack"\n')
    (engine / "loop" / "line.py").write_text('def line(words):\n    return f"stack {words}"\n')
    (engine / "loop" / "label.py").write_text('DETAILS = {"provider": "famstack"}\n')

    assert famstack_names(engine) == ["loop/label.py:1", "loop/line.py:2", "loop/tool.py:1"]
