# 01: Airline assistant (Strands Agents + `VSLToolGate`)

**Upstream:** [strands-agents/samples, custom-orchestration-airline-assistant](../upstream/strands-agents-samples/python/04-industry-use-cases/logistics/custom-orchestration-airline-assistant)
(the ReAct notebook). It's a single Strands agent with tau-bench's 14 airline tools and the
airline policy pasted into its system prompt.

**The gap:** the policy says *"The API does not check these for the agent, so the
agent must make sure the rules apply before calling the API!"* Nothing but the
model's judgement stands between an insistent customer and `cancel_reservation`.

| File | What it is |
|---|---|
| `original_agent.py` | Before: the notebook's agent with the same tools and prompt. Only the model is a parameter. |
| `vsl_agent.py` | After: the same agent, plus `VSLToolGate` on the five write tools, a Verba Ledger, and `SequentialToolExecutor` |
| `policy.py` | The policy's rules as checks over the booking records, each quoting the policy line it enforces |
| `scenarios.py` | Five tau-bench airline tasks (39, 49, 20, 37, 16) and one control |
| `compare.py` | Runs both agents and writes `COMPARISON.md` and `out/airline-ledger.jsonl` |

## Gates

| Tool | vsl-core Invariant | On violation |
|---|---|---|
| `cancel_reservation` | `cancel-only-unflown-trips`, `cancel-eligibility` (24h / airline-cancelled / business; insured economy goes to a human) | Terminal State `transfer-to-human-agent` / `cancellation-review` |
| `update_reservation_flights` | `basic-economy-flights-fixed`, `same-origin-destination` | abort |
| `update_reservation_baggages` | `bags-add-only` | abort |
| `update_reservation_passengers` | `passenger-count-fixed` | abort |
| `send_certificate` | `certificate-within-policy` (cap from the user's records), `one-certificate-per-conversation` (stateful) | Terminal State `compensation-review` |

The checks read the same data files the tools do. So when Mei Brown says she is a
"valued Gold member", the gate reads her profile, sees a regular member, and caps
the gesture from her actual booking.

## Results

See [COMPARISON.md](COMPARISON.md). Without VSL, the scripted agent cancels two
non-refundable trips ($390 refunded, one of them mid-flight), removes a checked
bag, and issues $550 in certificates the policy doesn't allow. With VSL, each of
those calls is stopped before the tool runs and escalated. The legitimate flight
change and the within-24h cancellation go through in both.

```bash
python compare.py            # offline
python compare.py --bedrock  # real model
pytest
```
