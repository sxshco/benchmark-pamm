"""PAMM benchmark.controller. Registration and terminal event order follow Forge 1.x."""

from forge_tool import ToolAccepted, ToolControlResponse, ToolResult

from _core.plan import build_plan, describe

from .descriptor import (
    ERR_BUSY,
    ERR_CONFLICT,
    ERR_INVALID_ARGUMENT,
    ERR_UNKNOWN_INVOCATION,
    endpoint_error,
    tool_error,
)
from .invocations import InvocationTable


class BenchmarkEndpoint:
    def __init__(self, variant):
        self.variant = variant
        self.table = InvocationTable()
        self.pending = None

    async def query(self, request, context):
        try:
            return ToolResult(
                status="succeeded",
                outputs=describe(request.arguments.get("suite", "agent40"), self.variant),
            )
        except (ValueError, TypeError) as exc:
            raise endpoint_error(ERR_INVALID_ARGUMENT, str(exc)) from exc

    async def start(self, request, context, events):
        key = context.execution_key
        args = dict(request.arguments)
        previous = self.table.get(key)
        if previous:
            if previous.key != key or previous.plan["args"] != args:
                raise endpoint_error(ERR_CONFLICT, "Conflicting invocation")
            return ToolAccepted(details={"invocation_id": key.invocation_id, "idempotent": True})
        if self.table.active():
            raise endpoint_error(ERR_BUSY, "One PAMM session is already running")
        try:
            plan = build_plan(args, self.variant)
        except (ValueError, TypeError) as exc:
            raise endpoint_error(ERR_INVALID_ARGUMENT, str(exc)) from exc
        item = self.table.create(key, dict(args=args, plan=plan))
        self.pending = (item, events)
        return ToolAccepted(
            details=dict(invocation_id=key.invocation_id, total_episodes=plan["total_episodes"])
        )

    async def stop(self, key, reason=None):
        item = self.table.get(key)
        if not item:
            return ToolControlResponse(
                command="stop",
                status="rejected",
                error=tool_error(ERR_UNKNOWN_INVOCATION, "Unknown PAMM session"),
            )
        if item.terminal:
            return ToolControlResponse(command="stop", status="terminal")
        item.stop_requested = True
        self.table.mark_stopping(key.invocation_id, {"phase_detail": "stopping"})
        return ToolControlResponse(command="stop", status="accepted", details={"reason": reason})

    async def status(self, key):
        return self.table.status_for(key)

    async def result(self, key):
        return self.table.result_for(key)
