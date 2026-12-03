# Attribution findings

<!-- Template for scripts/70-probe-attribution.py (BUILD-SPEC 12.4). The script fills every
{{placeholder}} and writes out/attribution-findings.md (git-ignored: it can contain user IDs).
Edit the wording here, not in the generated report. -->

| | |
|---|---|
| Generated (UTC) | {{generated}} |
| Test window (UTC) | {{window}} |
| Workspace | {{workspace}} |
| Test plan | {{plan}} |
| Testers with IDs | {{testers}} |
| Fix 3 accuracy threshold | {{threshold}} |

## Summary

{{summary}}

Results: **PASS** and **FAIL** answer the question. **INCONCLUSIVE** means the window had no data
for the test (for example no audit records yet, or no Teams or Copilot traffic); rerun after step
11 of the runbook and the audit delay.

## Decision

{{decision}}

---

## T1. Which audit record type and agent IDs do Foundry agents produce, and how long do they take to appear?

Drives: `auditOperations`, the catalog join key, the expected audit latency.

{{T1}}

## T2. Fix 1: do Foundry traces carry the user?

Drives: whether Fix 1 is the primary path for all agents (pilot exit criterion).

{{T2}}

## T3. What's the audit-to-span time skew?

Drives: `skewSec` and the minimum `windowSec`.

{{T3}}

## T4. Does `aadObjectId` reach the hosted agent?

Drives: whether Fix 2 is high confidence for hosted agents.

{{T4}}

## T5. Is `x-agent-user-id` stable per user?

Drives: whether `fn_PlatformUserMap` is reliable, or not needed at all.

{{T5}}

## T6. Is there a conversation-level join key?

Drives: whether the Fix 3 time join can become an exact join.

{{T6}}

## T7. How accurate is Fix 3 under concurrency?

Drives: whether FinOps uses Fix 3 for chargeback or only for showback.

{{T7}}

## R1. No double counting

{{R1}}

## R2. Totals invariant

{{R2}}
