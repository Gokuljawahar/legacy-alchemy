"""Hard constraint (R5.2): no external LLM provider SDKs or LLM HTTP calls.

All model reasoning goes through Kiro. This test walks every module under `src/`
and the declared dependencies, so a provider import fails the build.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]

BANNED_MODULES = {
    "openai",
    "anthropic",
    "cohere",
    "litellm",
    "mistralai",
    "ollama",
    "groq",
    "langchain",
    "langchain_core",
    "google.generativeai",
    "google.genai",
    "vertexai",
    "boto3",
    "requests",
    "httpx",
    "aiohttp",
    "urllib3",
    "urllib.request",
    "http.client",
}
BANNED_DISTRIBUTIONS = {
    "openai",
    "anthropic",
    "cohere",
    "litellm",
    "mistralai",
    "ollama",
    "groq",
    "langchain",
    "boto3",
    "google-generativeai",
    "google-genai",
    "requests",
    "httpx",
    "aiohttp",
    "urllib3",
}


def banned_imports(source: str) -> list[str]:
    """Banned module names imported by *source* (top level, nested, or lazy)."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        for name in names:
            if any(name == b or name.startswith(b + ".") for b in BANNED_MODULES):
                found.append(name)
    return found


def test_detector_flags_each_import_style() -> None:
    assert banned_imports("import openai") == ["openai"]
    assert banned_imports("from anthropic import Anthropic")[0] == "anthropic"
    assert banned_imports("def f():\n    import requests\n") == ["requests"]
    assert banned_imports("from urllib.request import urlopen")[0] == "urllib.request"
    assert banned_imports("from urllib import request") == ["urllib.request"]
    assert banned_imports("import json, os") == []


def test_no_provider_imports_in_src() -> None:
    offenders: dict[str, list[str]] = {}
    for path in sorted((ROOT / "src").rglob("*.py")):
        hits = banned_imports(path.read_text(encoding="utf-8"))
        if hits:
            offenders[str(path.relative_to(ROOT))] = hits
    assert offenders == {}


def _dist_name(requirement: str) -> str:
    return re.split(r"[\s;\[<>=!~]", requirement.strip(), maxsplit=1)[0].lower()


def test_no_provider_distributions_declared() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    declared = list(project.get("dependencies", []))
    for extra in project.get("optional-dependencies", {}).values():
        declared += extra
    assert {_dist_name(d) for d in declared} & BANNED_DISTRIBUTIONS == set()
