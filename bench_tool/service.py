"""One Forge endpoint per node. A session is driven only outside dispatch."""

import asyncio
import time
import uuid

from forge_msgs import ToolMessage
from forge_tool import ToolEndpointHandler, ToolEvent
from forge_tool.dora import DoraToolEndpointBinding, tool_envelope_to_message, tool_message_to_envelope

from .lease import EndpointLease


class Service:
    def __init__(self, node, descriptor, operations):
        self.node = node
        self.loop = asyncio.Runner()
        instance = str(uuid.uuid4())
        self.lease = EndpointLease(descriptor, instance)
        handler = ToolEndpointHandler(descriptor, endpoint_instance_id=instance, operations=operations)
        self.binding = DoraToolEndpointBinding(handler, event_sink=self.send)

    async def send(self, batch):
        self.node.send_output("tool_out", batch)

    def emit(self, emitter, kind, data):
        self.loop.run(emitter.emit(ToolEvent(type=kind, data=data)))

    def receive(self, value):
        msg = tool_message_to_envelope(ToolMessage.from_arrow(value))
        if msg.message_type == "endpoint.registry.response":
            self.lease.acknowledge(msg, time.monotonic())
            return
        for batch in self.loop.run(self.binding.dispatch_input(value)):
            self.node.send_output("tool_out", batch)

    def run(self, handler):
        try:
            for ev in self.node:
                if ev["type"] == "STOP":
                    break
                if ev["type"] == "ERROR":
                    raise RuntimeError(ev.get("error"))
                registration = self.lease.poll(time.monotonic())
                if registration:
                    self.node.send_output("tool_out", tool_envelope_to_message(registration).to_arrow())
                if ev["type"] != "INPUT":
                    continue
                if ev["id"] == "tool_in":
                    self.receive(ev["value"])
                else:
                    handler(ev)
        finally:
            envelope = self.lease.stop()
            if envelope:
                try:
                    self.node.send_output("tool_out", tool_envelope_to_message(envelope).to_arrow())
                except Exception:
                    pass
            self.loop.close()
