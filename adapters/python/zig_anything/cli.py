"""zig-anything CLI. Commands are provisional (CONCEPT.md section 10)."""

from __future__ import annotations

import argparse
import sys

from . import agent, bench, bridge, gate, integrate, manifest, recorder, verifier


def _print_verify(report: dict) -> None:
    print(f"verify {report['migration']}: {report['cases_recorded']} recorded cases")
    for r in report["modes"]:
        status = "PASS" if r["passed"] else "FAIL"
        line = f"  {r['mode']:<12} {status}  replayed={r['replayed']} mismatches={r['mismatches']}"
        if r["crashed"]:
            line += f"  CRASHED at case {r['crash_case']}: {r['detail']}"
        elif not r["compiled"]:
            line += "  did not compile"
        print(line)
    result = "PASS" if report["passed"] else "FAIL"
    if report["passed"] and not report["levels"]["V2_recorded_replay"]:
        result += " (mismatches allowed by require_zero_mismatches = false)"
    print("result:", result)


def _print_bench(report: dict) -> None:
    w = report["workload"]
    print(f"bench {report['migration']}: {w['calls']} calls, {w['bytes']:,} bytes")
    for name, r in report["results"].items():
        print(f"  {name:<18} {r['us_per_call']:>10.3f} us/call   x{r['speedup_vs_python']}")


def _print_gate(report: dict) -> None:
    print(f"gate {report['migration']}:")
    for c in report["checks"]:
        line = f"  {'PASS' if c['passed'] else 'FAIL'}  {c['name']}"
        print(line + (f"  ({c['detail']})" if c["detail"] else ""))
    print("result:", "PASS" if report["passed"] else "FAIL")


def _bridge(args: argparse.Namespace) -> int:
    try:
        m_path, z_path, warnings = bridge.bridge(
            args.python_file,
            args.symbol,
            out_dir=args.out,
            args=args.args.split(",") if args.args else None,
            returns=args.returns,
            force=args.force,
        )
    except bridge.BridgeError as e:
        print(f"bridge: {e}", file=sys.stderr)
        return 1
    print(f"wrote {m_path}\nwrote {z_path}")
    for w in warnings:
        print(f"warning: {w}")
    print(f"next: write the port in {z_path.name}, then `zig-anything gate {m_path.parent}`")
    return 0


def _integrate(cmd: str, m: manifest.Manifest) -> int:
    if cmd == "enable":
        try:
            record = integrate.enable(m)
        except verifier.NotVerified as e:
            print(f"enable refused: {e}", file=sys.stderr)
            return 1
        print(f"enabled {m.id}: {record['library']} ({record['mode']})")
    elif cmd == "disable":
        was = integrate.disable(m)
        print(f"disabled {m.id}" if was else f"{m.id} was not enabled")
    else:
        lib, reason = integrate.status(m)
        print(f"{m.id}: zig ({lib.name})" if lib else f"{m.id}: python ({reason})")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="zig-anything")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("bridge", help="create a manifest and Zig stub from a Python function")
    b.add_argument("python_file")
    b.add_argument("symbol")
    b.add_argument(
        "--out", help="directory for the manifest and stub (default: next to the Python file)"
    )
    b.add_argument("--args", help="override argument types, comma-separated, e.g. bytes,u32")
    b.add_argument("--returns", help="override the return type, e.g. u32 or bytes")
    b.add_argument("--force", action="store_true", help="overwrite existing files")

    for name, help_ in [
        ("record", "record Python reference behavior"),
        ("verify", "build the Zig target and replay recorded behavior"),
        ("gate", "definition of done: stub, fmt, zig test, replay, fresh cases, pasted answers"),
        ("bench", "compare latency against the Python reference"),
        ("go", "record, gate, then bench if the gate passes"),
        ("enable", "let @accelerate call the gated port (refused unless the gate passed)"),
        ("disable", "roll back: @accelerate runs Python again"),
        ("status", "say whether @accelerate would run Zig or Python, and why"),
    ]:
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("manifest", help="zig-anything.toml or its directory")
        if name == "go":
            sp.add_argument(
                "--agent",
                help="command that reads a prompt on stdin and edits the port, "
                'e.g. "claude -p --permission-mode acceptEdits"',
            )
            sp.add_argument("--rounds", type=int, default=3, help="maximum agent turns (default 3)")
    args = p.parse_args(argv)

    if args.cmd == "bridge":
        return _bridge(args)

    m = manifest.load(args.manifest)
    if args.cmd in ("enable", "disable", "status"):
        return _integrate(args.cmd, m)
    if args.cmd in ("record", "go"):
        path = recorder.record(m)
        print(f"recorded {sum(1 for _ in path.open())} cases -> {path}")
    if args.cmd == "verify":
        report = verifier.verify(m)
        _print_verify(report)
        if not report["passed"]:
            return 1
    if args.cmd == "go" and args.agent:

        def show(r: agent.Round, report: dict) -> None:
            status = "PASS" if r.gate_passed and not r.tampered else "FAIL"
            line = f"round {r.round}: agent exit {r.agent_exit} in {r.seconds}s, gate {status}"
            if r.failed_checks:
                line += f" (failed: {', '.join(r.failed_checks)})"
            if r.tampered:
                line += f" (reverted edits to: {', '.join(r.tampered)})"
            print(line)

        result = agent.loop(m, args.agent, args.rounds, on_round=show)
        print(f"agent log: {m.evidence_dir / 'agent'}")
        if not result.passed:
            print(f"result: FAIL after {len(result.rounds)} round(s)")
            return 1
    elif args.cmd in ("gate", "go"):
        report = gate.gate(m)
        _print_gate(report)
        if not report["passed"]:
            return 1
    if args.cmd in ("bench", "go"):
        try:
            _print_bench(bench.bench(m))
        except verifier.NotVerified as e:
            print(f"bench refused: {e}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
