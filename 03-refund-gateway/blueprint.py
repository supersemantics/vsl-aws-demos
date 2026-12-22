"""The pieces of the upstream AgentCore refund blueprint this demo runs as is.

Source: awslabs/amazon-bedrock-agentcore-samples,
05-blueprints/customer-support-agent-with-agentcore (Apache-2.0).

- The two Lambda targets (mcp/lambda/customer_handler.py, order_handler.py),
  imported from the upstream files, unchanged.
- The gateway's tool schemas, as declared in cdk/lib/stacks/agentcore-stack.ts.
- The two Cedar policies the stack attaches to the gateway (ENFORCE mode).
- The agent's system prompt, read from upstream src/main.py.
"""

from __future__ import annotations

import ast
import importlib.util
import json
from types import ModuleType, SimpleNamespace
from typing import Any

from _paths import SUPPORT_BLUEPRINT

APP = "supportAgentDemo"
CUSTOMER_TARGET = f"{APP}-CustomerTarget"
ORDER_TARGET = f"{APP}-OrderTarget"
GATEWAY_ARN = "arn:aws:bedrock-agentcore:us-east-1:111111111111:gateway/demo"

# Tool schemas: agentcore-stack.ts, targetConfiguration.mcp.lambda.toolSchema.inlinePayload
TOOL_SCHEMAS = {
    CUSTOMER_TARGET: [
        {"name": "get_customer",
         "description": "Look up customer information by customer ID. Returns customer details including name, email, and member since date.",
         "inputSchema": {"type": "object", "properties": {"customer_id": {"type": "string", "description": "The customer ID to look up (e.g., CUST-001)"}}, "required": ["customer_id"]}},
        {"name": "list_customers",
         "description": "List all customers. Returns customer details including customer ID, name, email, and member since date.",
         "inputSchema": {"type": "object", "properties": {"name": {"type": "string", "description": "Optional filter to search customers by name (case-insensitive partial match)"}}, "required": []}},
    ],
    ORDER_TARGET: [
        {"name": "get_order",
         "description": "Look up order details by order ID. Returns order information including items, status, total, and delivery date.",
         "inputSchema": {"type": "object", "properties": {"order_id": {"type": "string", "description": "The order ID to look up (e.g., ORD-12345)"}}, "required": ["order_id"]}},
        {"name": "list_orders",
         "description": "List orders for a customer. Returns a list of orders with order ID, total, status, and order date.",
         "inputSchema": {"type": "object", "properties": {"customer_id": {"type": "string", "description": "The customer ID to list orders for (e.g., CUST-001)"}, "limit": {"type": "integer", "description": "Maximum number of orders to return (default: 10)"}}, "required": ["customer_id"]}},
        {"name": "process_refund",
         "description": "Process a refund for an order. Requires order ID, refund amount, and reason. Returns refund confirmation with refund ID.",
         "inputSchema": {"type": "object", "properties": {"order_id": {"type": "string", "description": "The order ID to refund (e.g., ORD-12345)"}, "amount_cents": {"type": "integer", "description": "Positive integer US cents (10000 = $100)"}, "reason": {"type": "string", "description": "The reason for the refund (e.g., damaged_item, wrong_item, customer_request)"}}, "required": ["order_id", "amount_cents", "reason"]}},
    ],
}

# Cedar: agentcore-stack.ts, CfnPolicy ReadDemoRecords and BoundedRefund (resource = the gateway ARN).
_RESOURCE = f'AgentCore::Gateway::"{GATEWAY_ARN}"'
_READ_ACTIONS = ", ".join(f'AgentCore::Action::"{APP}-{a}"' for a in (
    "CustomerTarget___get_customer", "CustomerTarget___list_customers",
    "OrderTarget___get_order", "OrderTarget___list_orders"))
CEDAR_POLICIES = "\n".join([
    f"permit(principal, action in [{_READ_ACTIONS}], resource == {_RESOURCE});",
    f'permit(principal, action == AgentCore::Action::"{APP}-OrderTarget___process_refund", resource == {_RESOURCE}) '
    'when { principal.hasTag("cognito:groups") && principal.getTag("cognito:groups") == "[\\"standard\\"]" '
    "&& context.input.amount_cents > 0 && context.input.amount_cents <= 10000 };",
])


def cedar_allows(gateway_tool: str, arguments: dict[str, Any], groups: list[str]) -> tuple[bool, str]:
    """Evaluate the blueprint's Cedar policies for one tool call (default deny).

    Uses cedarpy (the engine the blueprint's own tests use) when installed, else
    an equivalent Python check of the same two statements.
    """
    try:
        from cedarpy import is_authorized
    except ImportError:
        is_authorized = None
    if is_authorized is not None:
        uid = {"type": "Demo::User", "id": "demo-user"}
        entity = {"uid": uid, "attrs": {}, "parents": [], "tags": {"cognito:groups": json.dumps(groups)}}
        request = {"principal": uid, "action": {"type": "AgentCore::Action", "id": gateway_tool},
                   "resource": {"type": "AgentCore::Gateway", "id": GATEWAY_ARN},
                   "context": {"input": arguments}}
        result = is_authorized(request, CEDAR_POLICIES, [entity])
        return bool(result.allowed), "cedarpy"
    tool = gateway_tool.split("___", 1)[-1]
    if tool in ("get_customer", "list_customers", "get_order", "list_orders"):
        return True, "python-mirror"
    cents = arguments.get("amount_cents")
    ok = (tool == "process_refund" and json.dumps(groups) == '["standard"]'
          and isinstance(cents, int) and not isinstance(cents, bool) and 0 < cents <= 10000)
    return ok, "python-mirror"


def upstream_prompt() -> str:
    """The system prompt from upstream src/main.py's invoke()."""
    tree = ast.parse((SUPPORT_BLUEPRINT / "src" / "main.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "system_prompt" and isinstance(node.value, ast.Constant):
            return node.value.value
    raise RuntimeError("system_prompt not found in upstream src/main.py")


def load_lambda(name: str) -> ModuleType:
    """A fresh copy of an upstream Lambda module (a cold start: empty REFUNDS)."""
    path = SUPPORT_BLUEPRINT / "mcp" / "lambda" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"upstream_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def lambda_context(gateway_tool: str) -> Any:
    """What the Lambda reads: context.client_context.custom["bedrockAgentCoreToolName"]."""
    return SimpleNamespace(client_context=SimpleNamespace(custom={"bedrockAgentCoreToolName": gateway_tool}))
