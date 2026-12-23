"""Keep the frozen clipboard preflight helper's import closure small."""

import ast
from collections import deque
from importlib.abc import MetaPathFinder
from importlib.util import resolve_name
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
WORKER = "samsara.clipboard_preflight_worker"
EXPECTED = {
    "samsara",
    "samsara.clipboard",
    "samsara.clipboard_preflight_worker",
    "samsara.clipboard_recovery",
    "samsara.clipboard_snapshot",
    "samsara.constants",
    "samsara.injection_safety",
    "samsara.log",
    "samsara.paths",
    "samsara.runtime",
    "samsara.runtime.thread_registry",
    "samsara.typed_delivery",
    "samsara.typed_dispatch",
}
FORBIDDEN = {"cv2", "mediapipe", "torch", "tensorflow", "faster_whisper", "scipy", "PySide6"}


def _helper_excludes():
    spec = ast.parse((ROOT / "scripts/samsara.spec").read_text(encoding="utf-8"))
    analysis = next(
        node.value for node in spec.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "clipboard_analysis"
                for target in node.targets)
    )
    assert isinstance(analysis, ast.Call) and isinstance(analysis.func, ast.Name)
    assert analysis.func.id == "Analysis"
    return ast.literal_eval(next(kw.value for kw in analysis.keywords if kw.arg == "excludes"))


def _source(module):
    path = ROOT.joinpath(*module.split("."))
    package = path / "__init__.py"
    if package.is_file():
        return package
    source = path.with_suffix(".py")
    if source.is_file():
        return source
    return None


def _imports(module, source):
    package = module if source.name == "__init__.py" else module.rpartition(".")[0]
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = resolve_name("." * node.level + base, package)
            yield base
            for alias in node.names:
                child = f"{base}.{alias.name}"
                if _source(child) is not None:
                    yield child


def _import_chains(excluded):
    chains = {WORKER: (WORKER,)}
    pending = deque([WORKER])
    while pending:
        importer = pending.popleft()
        source = _source(importer)
        assert source is not None, " -> ".join(chains[importer])
        for target in sorted(set(_imports(importer, source))):
            parts = target.split(".")
            for end in range(1, len(parts) + 1):
                module = ".".join(parts[:end])
                if module in excluded:
                    break
                if module in chains:
                    continue
                chains[module] = (*chains[importer], module)
                if _source(module) is not None:
                    pending.append(module)
    return chains


def test_clipboard_helper_import_graph_stays_small():
    chains = _import_chains(set(_helper_excludes()))
    reached = {module for module in chains if module == "samsara" or module.startswith("samsara.")}
    unexpected = (reached - EXPECTED) | (FORBIDDEN & chains.keys())
    missing = EXPECTED - reached
    assert not (unexpected or missing), "\n".join([
        "Clipboard helper import graph changed.",
        *(f"Unexpected: {' -> '.join(chains[module])}" for module in sorted(unexpected)),
        *(f"Missing: {module} (no import chain from {WORKER})" for module in sorted(missing)),
    ])


def test_clipboard_helper_imports_with_bundle_excludes():
    # The gate permits test modules as child entry points. Keep sitecustomize
    # enabled so the test suite's child clipboard guard runs.
    result = subprocess.run(
        [sys.executable, "-s", "-B", "-m", "tests.test_clipboard_helper_bundle_1510"],
        cwd=ROOT, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr


def _probe_bundle_imports():
    excluded = set(_helper_excludes())

    class BlockExcluded(MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            if any(fullname == name or fullname.startswith(name + ".") for name in excluded):
                raise ModuleNotFoundError(f"Bundle excludes {fullname}", name=fullname)

    sys.meta_path.insert(0, BlockExcluded())
    from samsara import clipboard, clipboard_preflight_worker  # noqa: F401


if __name__ == "__main__":
    _probe_bundle_imports()
