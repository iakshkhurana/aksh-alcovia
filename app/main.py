"""HTTP layer. It parses requests and wraps results in the envelope; it holds no business rules.

Every tool response is HTTP 200 with {"ok": true, "data": ...} or
{"ok": false, "error": {"code": ..., "message": ...}}.
"""
from typing import Any

from fastapi import FastAPI, Request

from . import registry, store
from .access import identify
from .errors import ToolError

app = FastAPI(title="Alcovia assistant tool layer")


def ok(data: dict) -> dict:
    return {"ok": True, "data": data}


def fail(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


@app.get("/tools")
def list_tools() -> dict:
    return {"tools": registry.describe()}


@app.post("/reset")
def reset() -> dict:
    """Restore the original dataset and clear the action log."""
    store.reset()
    return ok({"reset": True})


@app.post("/tools/{name}")
async def call_tool(name: str, request: Request) -> dict:
    try:
        body: Any = await request.json()
    except ValueError:
        return fail("invalid_request", "The request body must be JSON: {\"caller_id\", \"role\", \"args\"}.")
    if not isinstance(body, dict):
        return fail("invalid_request", "The request body must be a JSON object with caller_id, role and args.")
    args = body.get("args", {})
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return fail("invalid_request", "args must be a JSON object.")

    tool = registry.TOOLS.get(name)
    if tool is None:
        return fail("not_found", f"There is no tool named '{name}'. GET /tools lists the available tools.")
    try:
        caller = identify(body.get("caller_id"), body.get("role"))
        return ok(tool.fn(caller, registry.check_args(tool, args)))
    except ToolError as e:
        return fail(e.code, e.message)
