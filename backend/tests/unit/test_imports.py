"""Exercise source boundaries, including local imports inside function bodies."""

import ast
import os
import subprocess
import sys
from importlib.util import resolve_name
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def _imports(path: Path, module: str):
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (name.name for name in node.names)
        elif isinstance(node, ast.ImportFrom):
            source = resolve_name("." * node.level + (node.module or ""), package)
            yield source
            yield from (f"{source}.{name.name}" for name in node.names)


def _reachable(module, graph):
    pending = [module]
    visited = set()
    while pending:
        item = pending.pop()
        if item in visited:
            continue
        visited.add(item)
        pending.extend(graph.get(item, ()))
    return visited


def test_dependency_direction():
    graph = {}
    for path in (BACKEND / "app").rglob("*.py"):
        module = ".".join(path.relative_to(BACKEND).with_suffix("").parts).removesuffix(".__init__")
        graph[module] = set(_imports(path, module))
        assert not {name.split(".")[0] for name in graph[module]} & {
            "offline",
            "training",
            "eval",
            "scripts",
            "perf",
            "tests",
        }, module

    domain = {
        "app.classification.codes",
        "app.classification.decision",
        "app.classification.evidence",
        "app.followup.schedule",
        "app.audio.normalizer",
        "app.analysis.errors",
    }
    application = {
        "app.analysis.pipeline",
        "app.analysis.ports",
        "app.analysis.contracts",
        "app.classification.reasoning",
    }
    assert domain | application <= graph.keys()
    for module in domain | application:
        deps = _reachable(module, graph)
        forbidden = {
            "fastapi",
            "httpx",
            "sqlalchemy",
            "torch",
            "transformers",
            "app.api",
            "app.persistence",
            "app.core.config",
            "app.schemas",
            "app.bootstrap",
            "app.classification.llm",
            "app.classification.ollama",
            "app.crm.webhook",
            "app.audio.service",
        }
        if module in domain:
            forbidden.add("pydantic")
        violations = {d for d in deps if any(d == f or d.startswith(f + ".") for f in forbidden)}
        assert not violations, (module, violations)
    for module, deps in graph.items():
        if module.startswith("app.api.v1.endpoints."):
            assert not any(
                d.startswith(("sqlalchemy", "app.persistence", "httpx", "app.core.database")) for d in deps
            )


def _isolated_imports(cwd, source, *, stdlib_only=False):
    # Isolate cwd and environment so a developer's .env is never used by the child.
    script = f"import sys; sys.path.insert(0, {str(BACKEND)!r})\n" + source
    flags = ["-I", "-B"]
    if stdlib_only:
        flags.append("-S")
    subprocess.run(
        [sys.executable, *flags, "-c", script],
        cwd=cwd,
        check=True,
        timeout=20,
        env={"PATH": os.environ["PATH"], "HOME": str(cwd)},
    )


def test_api_import_does_not_load_models_drivers_or_offline_tools(tmp_path):
    _isolated_imports(
        tmp_path,
        """
import socket
def deny(*args):
    raise AssertionError("unexpected network access")
socket.socket.connect = deny
from app.main import app
assert "/api/v1/candidates/analyze" in app.openapi()["paths"]
for name in ("torch", "transformers", "asyncpg", "sherpa_onnx", "offline", "eval", "training", "scripts", "perf"):
    assert name not in sys.modules, name
""",
    )


def test_training_preparation_and_csv_metrics_need_only_stdlib(tmp_path):
    _isolated_imports(
        tmp_path,
        """
from offline.transcripts import read_gipformer_transcripts
from training.examples import build_dataset_splits
from training.reporting import report_predictions
from training.train_reason_sft import main
from eval.metrics import score_call_decisions
from eval.label_io import read_labels
assert "app.core.config" not in sys.modules
""",
        stdlib_only=True,
    )
