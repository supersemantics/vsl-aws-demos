# 02: Order approval with a human in the loop (Strands Graph + `VSLToolGate`)

**Upstream:** [strands-agents/samples, human-in-the-loop-approval-agent](../upstream/strands-agents-samples/python/07-ux-demos/human-in-the-loop-approval-agent).
It's a five-agent Strands Graph: creator, risk_assessor, approval_gate, processor,
and rejection_handler. A `BeforeNodeCallEvent` hook auto-approves orders scoring
30 or less and interrupts for a human otherwise.

**The gap:** the human approval is real, but the graph trusts the model at two
points around it:

1. The risk score comes from the `order_total` the risk_assessor model passes to
   `assess_order_risk`. If it passes the wrong number, the score is wrong and the
   order may be auto-approved.
2. The processor re-reads the order ID and items from the previous agents' text
   for `place_order`. Nothing ties what ships to what was assessed or approved,
   and "Always call place_order exactly once" is only an instruction.

| File | What it is |
|---|---|
| `original_agent.py` | Before: loads `RISK_THRESHOLD`, `OrderApprovalHook` and `build_graph` from upstream `main.py` with `ast` and runs them unchanged, with no S3 session manager and with injectable models |
| `vsl_agent.py` | After: the same graph, plus an evidence hook, a ledgered human-approval record, and `VSLToolGate` on the processor's `place_order` |
| `scenarios.py` | One control and three slips (wrong total, approved 2 / placed 20, placed twice) |
| `compare.py` | Runs both graphs, answers interrupts as the approver, and writes `COMPARISON.md` and `out/order-approval-ledger.jsonl` |

## Gates on `place_order`

| vsl-core Invariant | Check |
|---|---|
| `order-matches-assessment` | The items and customer being placed are exactly the ones that were risk-assessed (and shown to the approver) |
| `risk-recomputed-from-catalog` | Re-runs the **upstream** scoring function with the total computed from catalog prices. Over 30, a recorded human approval for this exact order is required |
| `one-fulfilment-per-approval` | An approved order ships once |

Every violation enters Terminal State `order-review`. The approver's answer is
written to the ledger as a human-authorised transition naming the items approved.

## Results

See [COMPARISON.md](COMPARISON.md). Without VSL, $9,899.75 of stock ships
without a valid approval: 3 desks auto-approved on a $899.99 "total", 20
headphones on an approval for 2, and a chair order shipped twice. With VSL, all
three are stopped before stock moves. The low-risk control ships in both.

```bash
python compare.py            # offline
python compare.py --bedrock  # real models (the approver is still simulated)
pytest
```
