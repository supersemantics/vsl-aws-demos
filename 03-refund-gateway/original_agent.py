"""BEFORE: the upstream AgentCore support agent and its gateway, as shipped.

Source: awslabs/amazon-bedrock-agentcore-samples,
05-blueprints/customer-support-agent-with-agentcore (Apache-2.0).

The agent is upstream src/main.py's: a Strands Agent whose only tools are the
gateway's (``MCPClient(...).list_tools_sync()``), with the upstream system
prompt. The gateway enforces the blueprint's Cedar policies: refunds only for
the "standard" group and only 1 to 10000 cents per call. The order Lambda also
rejects a refund larger than the order total.

Left out for a local run: AgentCore Runtime, Memory and Cognito sign-in. The
gateway is the local stand-in in gateway.py.
"""

from __future__ import annotations

import _paths  # noqa: F401

from strands import Agent
from strands.tools.mcp import MCPClient

import blueprint
from gateway import LocalGateway

PROMPT = blueprint.upstream_prompt()


def build_gateway(**kwargs) -> LocalGateway:
    return LocalGateway(**kwargs)


def run_agent(model, gateway: LocalGateway, prompt: str, hooks=()) -> str:
    client = MCPClient(gateway.transport)
    with client:
        agent = Agent(model=model, tools=client.list_tools_sync(), system_prompt=PROMPT,
                      hooks=list(hooks), callback_handler=None)
        return str(agent(prompt)).strip()
