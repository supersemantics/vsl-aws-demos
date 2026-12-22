# 03: Refund blueprint on AgentCore Gateway (`VSLGatewayInterceptor` + Cedar)

**Upstream:** [awslabs/amazon-bedrock-agentcore-samples, customer-support-agent-with-agentcore](../upstream/agentcore-samples/05-blueprints/customer-support-agent-with-agentcore).
A Strands agent on AgentCore Runtime whose only tools come from an AgentCore
Gateway. The gateway runs in Cedar ENFORCE mode: refunds are allowed only for the
`standard` group and only 1 to 10000 cents per call. The order Lambda also
rejects a refund larger than the order total.

**The gap:** this is already a well-governed sample, and its README says what it
is not: *"not a payment processor or per-customer authorization system."* Cedar
and the Lambda each judge one call on its own, so neither can see that an order
was already refunded, or that a caller has refunded $285 in three $95 steps.

| File | What it is |
|---|---|
| `blueprint.py` | The upstream pieces used as is: Lambda handlers (imported from upstream files), tool schemas and Cedar policies from the CDK stack, and the agent prompt from upstream `main.py` |
| `gateway.py` | A local stand-in for the gateway: REQUEST interceptor, then Cedar, then Lambda, behind a real MCP session |
| `original_agent.py` | Before: upstream's agent (`MCPClient` tools + upstream prompt) against the gateway with Cedar only |
| `vsl_interceptor.py` | After: the interceptor Lambda code, with `VSLGatewayInterceptor` and two gates |
| `vsl_agent.py` | After: the **same, unchanged** agent, against the gateway with the interceptor attached |
| `compare.py` | Runs both and writes `COMPARISON.md` and `out/refund-gateway-ledger.jsonl` |

## Gates on `process_refund` (at the gateway, before Cedar)

| Gate | Kind | Check |
|---|---|---|
| `refund-within-unrefunded-balance` | Invariant, Terminal State `refund-review` | This refund plus all earlier refunds on the order ≤ the order total |
| `refund-daily-budget` | PreNode, Gamma > 1.2 | remaining daily budget / amount for the signed-in caller (JWT `sub`), $150 a day |

The state both gates need comes from the Verba Ledger, where each refund that
went through is recorded. The ledger is the memory Cedar doesn't have. In AWS,
use a hosted ledger (`RemoteLedgerStore`), because Lambda's disk doesn't persist.

## Results

See [COMPARISON.md](COMPARISON.md). Without VSL, $269.99 goes out that
shouldn't: a $79.99 order is refunded twice in full, and a caller stacks three
$95 refunds. With VSL, the second refund and the over-budget ones never reach
Cedar or the Lambda. Both README controls behave the same in both runs: the $10
refund goes through, and the $101 refund is still Cedar's to deny.

Two honest caveats the demo shows:

- **The agent keeps going.** Strands' MCP client turns the gateway's JSON-RPC
  error into an error tool result, so the refund doesn't happen but the run
  continues. In the scripted run, the agent even claims all three refunds went
  through. The blueprint's README warns *"A model response alone is not evidence
  of a Gateway policy decision"*: the ledger is. To stop the run itself, add
  vsl-strands in the agent too.
- **Simulated gateway.** The pipeline order and payloads follow AgentCore's
  documentation, and Cedar is evaluated with `cedarpy`, but this isn't a deployed
  gateway. To deploy, package `vsl_interceptor.py` with `vsl-agentcore` as a
  Lambda and attach it to the gateway as a REQUEST interceptor with
  `passRequestHeaders: true`.

```bash
python compare.py            # offline
python compare.py --bedrock  # real model, local gateway
pytest
```
