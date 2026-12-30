"""The package dependency graph of `familiar` is one-way and matches the approved map.

Every engine module belongs to one of ten sub-packages under `familiar/`.
The root `familiar/__init__.py` is the front door for adapters and tests. No
engine module imports from the root. These tests parse every Python file under
`familiar/` and `bot/` with `ast`. They resolve imports through package
`__init__.py` re-exports and assert that:

- no engine module lives at the root of `familiar/`,
- no engine module imports from the root `familiar`,
- the package-level arrows (including `TYPE_CHECKING` imports) match the
  approved 35-arrow map with no cycles,
- the adapter in `bot/` imports the engine only through its front door,
- every sub-package `__init__.py` opens with a one-sentence purpose,
- a fresh process can `import familiar` without a circular import error.
"""

from __future__ import annotations

import ast
import collections
import subprocess
import sys
from pathlib import Path

from .paths import FAMILIAR

PACKAGES = {
    "agent",
    "answering",
    "cache",
    "household",
    "kernel",
    "loop",
    "model",
    "presence",
    "sessions",
    "toolbox",
}

# The 35 approved package arrows: (source, target, kind), where kind is
# "runtime" or "type-only" (every import on the arrow is under TYPE_CHECKING).
ALLOWED_ARROWS: set[tuple[str, str, str]] = {
    ("agent", "answering", "runtime"),
    ("agent", "cache", "runtime"),
    ("agent", "household", "runtime"),
    ("agent", "kernel", "runtime"),
    ("agent", "loop", "runtime"),
    ("agent", "presence", "runtime"),
    ("agent", "sessions", "runtime"),
    ("agent", "toolbox", "runtime"),
    ("answering", "kernel", "runtime"),
    ("answering", "loop", "runtime"),
    ("answering", "presence", "type-only"),
    ("answering", "sessions", "type-only"),
    ("answering", "toolbox", "runtime"),
    ("bot", "agent", "runtime"),
    ("bot", "kernel", "runtime"),
    ("bot", "model", "runtime"),
    ("bot", "presence", "runtime"),
    ("bot", "sessions", "runtime"),
    ("bot", "toolbox", "runtime"),
    ("cache", "kernel", "type-only"),
    ("cache", "sessions", "runtime"),
    ("household", "kernel", "runtime"),
    ("household", "toolbox", "runtime"),
    ("kernel", "model", "runtime"),
    ("loop", "cache", "type-only"),
    ("loop", "kernel", "runtime"),
    ("loop", "model", "runtime"),
    ("loop", "presence", "runtime"),
    ("loop", "sessions", "runtime"),
    ("loop", "toolbox", "runtime"),
    ("presence", "kernel", "runtime"),
    ("presence", "toolbox", "runtime"),
    ("sessions", "kernel", "type-only"),
    ("sessions", "model", "runtime"),
    ("toolbox", "kernel", "runtime"),
    # A command's picture is made small by the one owner of size limits (`model.images`).
    ("toolbox", "model", "runtime"),
}


def test_engine_modules_live_in_the_approved_subpackages():
    root_py = sorted(p.name for p in (FAMILIAR / "familiar").glob("*.py"))
    assert root_py == ["__init__.py"], f"unexpected root engine modules: {root_py}"

    subpackages = {
        p.name for p in (FAMILIAR / "familiar").iterdir()
        if p.is_dir() and (p / "__init__.py").is_file()
    }
    assert subpackages == PACKAGES


def test_no_engine_module_imports_the_root_package():
    offenders: list[str] = []
    for path in sorted((FAMILIAR / "familiar").rglob("*.py")):
        if path == FAMILIAR / "familiar" / "__init__.py":
            continue
        parts = list(path.relative_to(FAMILIAR).with_suffix("").parts)
        is_init = parts[-1] == "__init__"
        mod = ".".join(parts[:-1] if is_init else parts)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if _absolute(mod, is_init, node.level, node.module) == "familiar":
                    offenders.append(f"{path.relative_to(FAMILIAR)}:{node.lineno}")
            elif isinstance(node, ast.Import):
                if any(alias.name == "familiar" for alias in node.names):
                    offenders.append(f"{path.relative_to(FAMILIAR)}:{node.lineno}")
    assert not offenders, f"engine modules import root familiar: {offenders}"


def test_package_arrows_match_the_approved_map_with_no_cycles():
    arrows = _package_arrows(FAMILIAR)
    assert _cycles(arrows) == [], f"package cycles found: {_cycles(arrows)}"
    extra = sorted(arrows - ALLOWED_ARROWS)
    missing = sorted(ALLOWED_ARROWS - arrows)
    assert not extra and not missing, f"extra={extra}, missing={missing}"


def test_the_adapter_imports_the_engine_only_through_its_front_door():
    """`bot/` names `familiar` and nothing below it: what the adapter needs is
    promised there, and every other module may change behind it."""
    offenders: list[str] = []
    for path in sorted((FAMILIAR / "bot").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            # The adapter reaches the engine relatively (`from ..familiar import`).
            names = [node.module or ""] if isinstance(node, ast.ImportFrom) \
                else [a.name for a in node.names] if isinstance(node, ast.Import) else []
            offenders += [f"{path.relative_to(FAMILIAR)}:{node.lineno} {name}" for name in names
                          if name.startswith("familiar.")]
    assert not offenders, f"the adapter reaches past the front door: {offenders}"


def test_every_package_init_opens_with_its_one_purpose():
    for pkg in sorted(PACKAGES):
        init = FAMILIAR / "familiar" / pkg / "__init__.py"
        doc = ast.get_docstring(ast.parse(init.read_text(encoding="utf-8"))) or ""
        first_line = doc.splitlines()[0].strip() if doc else ""
        assert first_line and first_line.endswith("."), (
            f"{init.relative_to(FAMILIAR)} must open with a one-sentence summary"
        )


def test_fresh_import_of_familiar_has_no_circular_import():
    result = subprocess.run(
        [sys.executable, "-c", "import familiar"],
        cwd=FAMILIAR,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


# ── AST graph builder ─────────────────────────────────────────────────────


def _collect_files(root: Path) -> dict[str, tuple[Path, bool]]:
    files: dict[str, tuple[Path, bool]] = {}
    for base in ("familiar", "bot"):
        for path in sorted((root / base).rglob("*.py")):
            parts = list(path.relative_to(root).with_suffix("").parts)
            is_init = parts[-1] == "__init__"
            mod = ".".join(parts[:-1] if is_init else parts)
            files[mod] = (path, is_init)
    return files


def _absolute(mod: str, is_init: bool, level: int, name: str | None) -> str:
    if not level:
        return name or ""
    parts = mod.split(".")
    if not is_init:
        parts = parts[:-1]
    parts = parts[: len(parts) - (level - 1)]
    return ".".join(parts + ([name] if name else []))


def _reexports(
    files: dict[str, tuple[Path, bool]], parsed: dict[str, ast.Module]
) -> dict[str, dict[str, tuple[str, str]]]:
    exports: dict[str, dict[str, tuple[str, str]]] = collections.defaultdict(dict)
    for mod, (_, is_init) in files.items():
        if not is_init:
            continue
        for node in parsed[mod].body:
            if isinstance(node, ast.ImportFrom):
                base = _absolute(mod, True, node.level, node.module)
                for alias in node.names:
                    exports[mod][alias.asname or alias.name] = (base, alias.name)
    return exports


def _resolve(
    base: str,
    name: str,
    files: dict[str, tuple[Path, bool]],
    exports: dict[str, dict[str, tuple[str, str]]],
    seen: tuple[str, ...] = (),
) -> str | None:
    full = f"{base}.{name}" if base else name
    if full in files:
        return full
    if base in exports and name in exports[base] and base not in seen:
        next_base, next_name = exports[base][name]
        return _resolve(next_base, next_name, files, exports, seen + (base,))
    return base if base in files else None


def _type_only_nodes(tree: ast.AST) -> set[int]:
    out: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and "TYPE_CHECKING" in ast.dump(node.test):
            for child in ast.walk(node):
                out.add(id(child))
    return out


def _package_of(mod: str) -> str:
    parts = mod.split(".")
    if parts[0] == "bot":
        return "bot"
    if len(parts) >= 3 and parts[0] == "familiar":
        return parts[1]
    return "familiar"


def _package_arrows(root: Path) -> set[tuple[str, str, str]]:
    files = _collect_files(root)
    parsed = {m: ast.parse(p.read_text(encoding="utf-8")) for m, (p, _) in files.items()}
    exports = _reexports(files, parsed)
    agg: dict[tuple[str, str], bool] = {}

    for mod, (_, is_init) in files.items():
        if is_init:
            continue
        tree = parsed[mod]
        tonly = _type_only_nodes(tree)
        src_pkg = _package_of(mod)
        for target, is_runtime in _module_targets(mod, tree, tonly, files, exports):
            dst_pkg = _package_of(target)
            if src_pkg != dst_pkg:
                agg[(src_pkg, dst_pkg)] = agg.get((src_pkg, dst_pkg), False) or is_runtime

    return {(src, dst, "runtime" if rt else "type-only") for (src, dst), rt in agg.items()}


def _module_targets(
    mod: str,
    tree: ast.AST,
    tonly: set[int],
    files: dict[str, tuple[Path, bool]],
    exports: dict[str, dict[str, tuple[str, str]]],
) -> list[tuple[str, bool]]:
    targets: list[tuple[str, bool]] = []
    for node in ast.walk(tree):
        is_runtime = id(node) not in tonly
        if isinstance(node, ast.ImportFrom):
            base = _absolute(mod, False, node.level, node.module)
            if not base.startswith(("familiar", "bot")):
                continue
            for alias in node.names:
                target = _resolve(base, alias.name, files, exports)
                if target and target != mod:
                    targets.append((target, is_runtime))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith(("familiar", "bot")) and alias.name in files:
                    targets.append((alias.name, is_runtime))
    return targets


def _cycles(arrows: set[tuple[str, str, str]]) -> list[list[str]]:
    graph: dict[str, set[str]] = collections.defaultdict(set)
    for src, dst, _ in arrows:
        graph[src].add(dst)
    found: list[list[str]] = []
    stack: list[str] = []
    state: dict[str, int] = {}

    def dfs(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(graph[node]):
            if state.get(nxt) == 1:
                found.append(stack[stack.index(nxt) :] + [nxt])
            elif nxt not in state:
                dfs(nxt)
        stack.pop()
        state[node] = 2

    for node in sorted(graph):
        if node not in state:
            dfs(node)
    return found
