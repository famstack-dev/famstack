"""The modules in `lib/stack` import each other one way.

In a cycle, one module is imported while another is only half loaded. Then
`from stack.x import name` can fail for a reason that its line does not
show, and it depends on which module came first. Only imports at the top of
a module count, because one inside a function runs after both are loaded.
"""

import ast
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

LIB = Path(__file__).resolve().parents[3] / "lib"


def _modules() -> dict[str, Path]:
    """Every module of the framework by its dotted name."""
    found = {}
    for path in (LIB / "stack").rglob("*.py"):
        parts = path.relative_to(LIB).with_suffix("").parts
        found[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = path
    return found


def _top_level(body: list[ast.stmt]):
    """The import statements that run when the module loads."""
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
        elif isinstance(node, ast.Try):
            yield from _top_level([*node.body, *(s for h in node.handlers for s in h.body), *node.orelse])


def _imported(name: str, path: Path, modules: dict[str, Path]) -> set[str]:
    """The framework modules that the imports of `name` name: the module of
    `from .x import function`, and `x.y` of `from .x import y`. A package
    that Python only loads on the way to its module is not named."""
    found = set()
    for node in _top_level(ast.parse(path.read_text(encoding="utf-8")).body):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
            continue
        package = name.split(".") if path.name == "__init__.py" else name.split(".")[:-1]
        above = package[:len(package) - node.level + 1] if node.level else []
        base = ".".join([*above, *([node.module] if node.module else [])])
        found.update(member if (member := f"{base}.{alias.name}") in modules else base
                     for alias in node.names)
    return found & modules.keys() - {name}


def test_no_module_of_the_framework_imports_itself_through_another():
    modules = _modules()
    graph = {name: _imported(name, path, modules) for name, path in modules.items()}
    assert "stack.render" in graph["stack.caddy"], "the reader of imports sees none"

    try:
        TopologicalSorter(graph).prepare()
        cycle = []
    except CycleError as e:
        cycle = e.args[1]

    assert cycle == [], " <- ".join(cycle)
