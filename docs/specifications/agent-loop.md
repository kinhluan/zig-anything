# Agent loop (`go --agent`)

Status: implemented in `adapters/python/zig_anything/agent.py` (MVP of the
Agent Gateway, CONCEPT.md section 8.5).

```bash
zig-anything bridge mod.py my_function --returns u32
zig-anything go . --agent "claude -p --permission-mode acceptEdits --allowedTools Read,Edit,Write" --rounds 3
```

## Contract with the agent

The agent is any command that reads a prompt on **stdin** and edits files in
its working directory (the unit's directory). The harness sets:

| Variable | Value |
| --- | --- |
| `ZIG_ANYTHING_TARGET` | Absolute path of the Zig file to write |
| `ZIG_ANYTHING_ROUND` | Round number, starting at 1 |

The agent's exit code and output are logged, never trusted. Only `gate`
decides whether a round passed.

## Rounds

1. Round 1 prompt: the Python reference, the current Zig file (usually the
   `bridge` stub), the required C ABI signature, and the rules (edit only the
   Zig file, no special-casing, safe in both build modes, `zig fmt` clean).
   A `bytes` return is an owned `za.allocator` slice passed out through
   `out_ptr` and `out_len`; the port must not free it (0009).
2. After the agent exits, the harness restores the Python reference and the
   manifest if they changed, re-records the corpus, and runs `gate`.
3. If the gate failed, the next prompt lists the failed checks with their
   details, up to 5 counterexamples (arguments truncated to 80 characters),
   any reverted files, and the current Zig file.
4. The loop stops at the first round whose gate passes with no reverted files,
   or after `--rounds` rounds (default 3). Exit code 1 if no round passed.

A round in which the agent edited a protected file never ends the loop, even
if its port passes: the next round has to pass cleanly.

## Evidence

```text
.zig-anything/<id>/agent/
├── round-N-prompt.md   exact prompt sent
├── round-N.log         command, exit code, duration, stdout, stderr
└── history.json        per round: agent exit, seconds, gate result, failed checks, reverted files
```

## Notes on agents

- `claude -p` needs edit permission without prompts (`--permission-mode
  acceptEdits`). Without Bash in `--allowedTools`, it cannot run the gate
  itself; the loop still verifies every round.
- The gate checks correctness, not speed. A first run with Claude Haiku on
  Adler-32 passed in round 1 with a modulo per byte, about 3x slower than the
  hand-written port that reduces once per 5552 bytes.
