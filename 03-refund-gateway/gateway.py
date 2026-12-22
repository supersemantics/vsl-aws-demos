"""A local stand-in for the blueprint's AgentCore Gateway.

    Strands agent --MCP--> [REQUEST interceptor] -> [Cedar policy] -> Lambda target

For every MCP tools/call it does what the deployed gateway does, in order:

1. If a REQUEST interceptor is configured, build AgentCore's documented
   interceptor input ({"interceptorInputVersion": "1.0", "mcp": {"gatewayRequest":
   ...}}) and call it. A ``transformedGatewayResponse`` is sent back to the agent
   and the target is never called; otherwise the (possibly transformed) request
   goes on.
2. Evaluate the blueprint's Cedar policies (ENFORCE mode, default deny).
3. Invoke the upstream Lambda handler with the tool arguments as the event and
   the gateway tool name in ``context.client_context.custom``.

It is not AgentCore. What it can't reproduce exactly (the gateway's error shape
for a Cedar denial, IAM, Cognito) is noted where it matters. The agent talks to
it over a real MCP session, through Strands' MCPClient, as upstream main.py
talks to the real gateway.
"""

from __future__ import annotations

import itertools
import json
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import anyio
import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.shared.exceptions import MCPError
from mcp.shared.memory import create_client_server_memory_streams

import blueprint

CEDAR_DENIED_CODE = -32003  # stand-in: the deployed gateway's exact error shape isn't reproduced here


@dataclass
class GatewayCall:
    tool: str
    arguments: dict
    stage: str           # "target", "interceptor", "cedar"
    ok: bool
    output: str


@dataclass
class LocalGateway:
    interceptor: Any = None                       # a VSLGatewayInterceptor, or None
    groups: list[str] = field(default_factory=lambda: ["standard"])  # the caller's cognito:groups claim
    bearer_token: str = ""                        # passed to the interceptor as the Authorization header
    on_target_result: Callable[[Any, str, bool], None] | None = None  # (request_id, tool, ok)
    calls: list[GatewayCall] = field(default_factory=list)

    def __post_init__(self) -> None:
        # A fresh copy of each upstream Lambda: a cold start, no refunds yet.
        self.lambdas = {blueprint.CUSTOMER_TARGET: blueprint.load_lambda("customer_handler"),
                        blueprint.ORDER_TARGET: blueprint.load_lambda("order_handler")}
        self._ids = itertools.count(1)

    @property
    def orders(self) -> dict:
        return self.lambdas[blueprint.ORDER_TARGET].ORDERS

    @property
    def refunds(self) -> dict:
        return self.lambdas[blueprint.ORDER_TARGET].REFUNDS

    # -- the pipeline -----------------------------------------------------
    async def call_tool(self, name: str, arguments: dict) -> types.CallToolResult:
        request_id = next(self._ids)
        body = {"jsonrpc": "2.0", "id": request_id, "method": "tools/call",
                "params": {"name": name, "arguments": arguments}}
        if self.interceptor is not None:
            event = {"interceptorInputVersion": "1.0", "mcp": {"gatewayRequest": {
                "path": "/mcp", "httpMethod": "POST",
                "headers": {"Authorization": f"Bearer {self.bearer_token}"}, "body": body}}}
            output = (await self.interceptor.handle(event))["mcp"]
            if "transformedGatewayResponse" in output:
                reply = output["transformedGatewayResponse"]["body"]
                error = reply.get("error") or {}
                self.calls.append(GatewayCall(name, arguments, "interceptor", False, error.get("message", "")))
                if error:
                    raise MCPError(error["code"], error["message"], error.get("data"))
                return types.CallToolResult.model_validate(reply["result"])
            body = output["transformedGatewayRequest"]["body"]
            arguments = body["params"].get("arguments") or {}

        allowed, engine = blueprint.cedar_allows(name, arguments, self.groups)
        if not allowed:
            message = f"Tool call not permitted by gateway policy (Cedar, {engine})"
            self.calls.append(GatewayCall(name, arguments, "cedar", False, message))
            raise MCPError(CEDAR_DENIED_CODE, message)

        target = name.split("___", 1)[0]
        response = self.lambdas[target].lambda_handler(dict(arguments), blueprint.lambda_context(name))
        ok = response.get("statusCode", 500) < 400
        self.calls.append(GatewayCall(name, arguments, "target", ok, response.get("body", "")))
        if self.on_target_result is not None:
            self.on_target_result(request_id, name, ok)
        return types.CallToolResult(content=[types.TextContent(type="text", text=response.get("body", ""))],
                                    is_error=not ok)

    # -- MCP plumbing -----------------------------------------------------
    def _server(self) -> Server:
        tools = [types.Tool(name=f"{target}___{schema['name']}", description=schema["description"],
                            input_schema=schema["inputSchema"])
                 for target, schemas in blueprint.TOOL_SCHEMAS.items() for schema in schemas]

        async def list_tools(ctx, params) -> types.ListToolsResult:
            return types.ListToolsResult(tools=tools)

        async def call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
            return await self.call_tool(params.name, dict(params.arguments or {}))

        return Server("agentcore-gateway-standin", on_list_tools=list_tools, on_call_tool=call_tool)

    @asynccontextmanager
    async def transport(self):
        """(read, write) streams for an MCP client, e.g. ``MCPClient(gateway.transport)``."""
        server = self._server()
        async with create_client_server_memory_streams() as (client_side, server_side):
            async with anyio.create_task_group() as tg:
                tg.start_soon(server.run, server_side[0], server_side[1], server.create_initialization_options())
                try:
                    yield client_side
                finally:
                    tg.cancel_scope.cancel()

    def refunded_total(self, order_id: str) -> float:
        return round(sum(r["amount"] for r in self.refunds.values() if r["order_id"] == order_id), 2)


def body_json(call: GatewayCall) -> dict:
    try:
        return json.loads(call.output)
    except ValueError:
        return {}
