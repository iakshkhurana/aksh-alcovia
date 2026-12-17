"""Tool registry: name, description, argument schema and implementation of every tool.

GET /tools is generated from this, so what the model reads and what the
server accepts can never drift apart. Tools are registered in later steps.
"""
from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    fn: Callable[..., dict]


TOOLS: dict[str, Tool] = {}


def describe() -> list[dict]:
    return [{"name": t.name, "description": t.description, "input_schema": t.input_schema}
            for t in TOOLS.values()]
