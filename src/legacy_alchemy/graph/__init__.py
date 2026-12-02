"""Code graph package.

`CodeGraph` (the relate-backed graph used by the CLI and agents today) lives in
`graph/legacy.py`. It is re-exported here lazily, so importing a pure submodule
such as `legacy_alchemy.graph.resolver` does not import `relate`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from legacy_alchemy.graph.legacy import GRAPH_FILE, CodeGraph

__all__ = ["GRAPH_FILE", "CodeGraph"]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from legacy_alchemy.graph import legacy

        return getattr(legacy, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
