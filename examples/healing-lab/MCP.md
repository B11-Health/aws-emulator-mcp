# Agent-facing diagnostic intelligence (companion v0.7.0)

The offline ecosystem MCP companion adds two read-only diagnostic tools
to its existing seven discovery and architecture tools. There is no
execution, mutation, repair authorization, arbitrary evidence ingestion,
or live health endpoint.

| Tool | Purpose |
|---|---|
| diagnostic_catalog | List three pinned historical run IDs, evidence references, decision meanings and finite synthetic test scope. |
| diagnostic_review | Replay one archived run by its exact run_id, return historical HEALTHY / REPAIR / HEALTHY decisions. |

At startup, the companion validates the policy digest, all three report
digests, challenge-bound observation gate, exact stage order, and expected
advisory decisions. Requests cannot provide file paths, executable code,
service endpoints or arbitrary reports. Results are snapshots of the
trusted checkout at startup, not live observations. The signed closed-loop
report is reviewed for recorded consistency only; this interface does not
verify its signature or consult the operational ledger.

Run the source-checkout companion:

```sh
python -B scripts/ecosystem_mcp.py
```

Example MCP tools/call parameters:

```json
{"name":"diagnostic_review","arguments":{"run_id":"ecosys-3367ad2702014b4e833178f3"}}
```

Agents should use ecosystem_discover and architecture_plan for capability
discovery and single-recipe design, then diagnostic_catalog and
diagnostic_review for historical failure evidence. REPAIR is an advisory
label; every result has repairAuthority=NONE, currentHealth=NOT_CHECKED,
liveRepairExecution=NOT_TESTED, executionAuthenticity=UNVERIFIED,
signatureVerification=NOT_CHECKED, ledgerAcceptance=NOT_CHECKED and
productionParity=UNVERIFIED. Never interpret a historical HEALTHY result
as a current service status.

The catalog reports the previously tested 40,960 synthetic combinations,
not 40,960 live faults. Missing-summary and unexpected-object conditions
remain synthetic-only. The diagnostic interface does not change the
existing registry's service/operation coverage or production verdicts.
The trusted Python checkout and offline audit hook are not an OS sandbox.

## Tests

```sh
python -B -m unittest discover -s tests -p test_diagnostic_registry.py
python -B -m unittest discover -s tests -p test_ecosystem_mcp.py
```

The six selected suites (diagnostic registry, MCP protocol, repair policy,
diagnostic replay, closed loop and live observation) passed 65 tests on
Linux and 53 on Windows, with 12 optional Windows skips. The preceding
local repair runner remains blocked and is not part of this branch.
