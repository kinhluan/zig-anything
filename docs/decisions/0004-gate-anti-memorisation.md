# 0004. Gate against memorised answers with fresh cases and a literal scan

- Status: accepted
- Date: 2026-12-09

## Context

Once a coding agent writes the port, the recorded corpus is both the test and
the easiest way to pass it. An agent under pressure can special-case recorded
inputs or build a lookup table from `recorded-cases.jsonl`; replay alone then
passes perfectly. go-anything's `gate` checks for answers pasted into the port
for the same reason.

## Decision

`gate` adds two independent checks on top of recorded replay:

1. **fresh-cases**: record the reference on new random inputs (a seed far from
   the recorded one), replay them on the port in every build mode, and require
   an exact match. This catches memorising the corpus in any form, since the
   port never saw these inputs.
2. **no-pasted-answers**: flag any integer literal in the port that equals a
   recorded result, is above 65535, and does not appear as a literal in the
   Python reference. This catches a single pasted answer, which random inputs
   are unlikely to hit.

## Consequences

- A lookup table over the whole corpus passes replay and fails both checks
  (tests/test_gate.py builds one to prove it).
- The literal scan can miss answers that are encoded (split, XOR-ed, computed
  from other constants) and can flag a legitimate constant that happens to equal
  a result. Both are accepted for now: the threshold and the reference-literal
  exclusion remove the common false positives (65521, 5552), and AGENTS.md
  states that special-casing inputs is a failed port regardless.
- Fresh cases cost one extra reference run and one replay per build mode.
  The full test suite went from about 1 to about 2.5 minutes.
- Only `int` results are scanned; `bytes` results will need a substring scan
  when bytes become a supported return type.
