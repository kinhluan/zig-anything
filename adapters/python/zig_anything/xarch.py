"""Cross-architecture check (the doc's gate 6).

Every configured target must compile, and every target this host can execute
must replay the recorded corpus exactly. Replay is a generated Zig test (see
`zigtest.py`), so it needs no Python on the target.

How a target is executed, first match wins:

- `native`, or the host's own OS and CPU: directly;
- x86_64 macOS on an Apple Silicon Mac: through Rosetta (`arch -x86_64`);
- Linux: a `qemu-<cpu>` user-mode emulator on PATH (Linux hosts), else Docker
  with `--platform linux/<cpu>` when its daemon is reachable;
- otherwise the target is reported as compiled only. It is never reported as
  passing without having run.
"""

from __future__ import annotations

import functools
import hashlib
import platform
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from . import leak, toolchain, zigtest
from .manifest import Manifest

QEMU_CPU = {"x86_64": "x86_64", "aarch64": "aarch64", "riscv64": "riscv64", "x86": "i386"}
DOCKER_CPU = {"x86_64": "amd64", "aarch64": "arm64", "riscv64": "riscv64", "x86": "386"}


@dataclass
class TargetResult:
    target: str
    compiled: bool = False
    ran: bool = False
    passed: bool = False
    runner: str = ""
    detail: str = ""


def host() -> tuple[str, str]:
    cpu = {"arm64": "aarch64", "amd64": "x86_64"}.get(platform.machine().lower(), "")
    cpu = cpu or platform.machine().lower()
    os_name = {"darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)
    return cpu, os_name


@functools.cache
def docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        p = subprocess.run(["docker", "info"], check=False, capture_output=True, timeout=10)
    except subprocess.TimeoutExpired:
        return False
    return p.returncode == 0


def run_command(target: str, binary: Path) -> tuple[list[str] | None, str]:
    """The command that executes `binary` for `target` on this host, and its runner name."""
    if target == "native":
        return [str(binary)], "native"
    cpu, _, os_name = target.partition("-")
    h_cpu, h_os = host()
    if os_name == h_os and cpu == h_cpu:
        return [str(binary)], "native"
    if os_name == "macos" == h_os and h_cpu == "aarch64" and cpu == "x86_64":
        return ["arch", "-x86_64", str(binary)], "rosetta"
    if os_name == "linux":
        qemu = shutil.which(f"qemu-{QEMU_CPU.get(cpu, cpu)}")
        if qemu:
            return [qemu, str(binary)], "qemu"
        if cpu in DOCKER_CPU and docker_ready():
            mount = f"{binary.parent}:/w:ro"
            image = ["--platform", f"linux/{DOCKER_CPU[cpu]}", "busybox"]
            env = ["-e", zigtest.NONCE_VAR]  # value comes from the docker CLI's environment
            run = ["docker", "run", "--rm", *env, "-v", mount, *image, f"/w/{binary.name}"]
            return run, "docker"
    return None, ""


def _first_error(text: str) -> str:
    return next((ln.strip() for ln in text.splitlines() if "error" in ln), "compile failed")


def _build_key(m: Manifest, cmd: list[str], test_file: Path) -> str:
    """Hash of everything the replay binary is built from.

    Zig's own cache is bypassed when `-femit-bin` names an output path, so
    unchanged inputs would rebuild every target on every gate run.
    """
    h = hashlib.sha256("\0".join(cmd).encode())
    for f in (m.target_file, toolchain.za_source(), test_file, test_file.parent / "cases.bin"):
        h.update(f.read_bytes())
    return h.hexdigest()


def check_target(
    m: Manifest, target: str, test_file: Path, out_dir: Path, cases: list[dict]
) -> TargetResult:
    r = TargetResult(target)
    binary = out_dir / f"replay-{target}"
    target_flags = [] if target == "native" else ["-target", target]
    cmd = leak.test_command(m, test_file)
    cmd[cmd.index("test") + 1 : cmd.index("test") + 1] = [
        *target_flags,
        "-O",
        "ReleaseSafe",
        "--test-no-exec",
        f"-femit-bin={binary}",
    ]
    key_file = out_dir / f"{target}.key"
    key = _build_key(m, cmd, test_file)
    if not (binary.exists() and key_file.exists() and key_file.read_text() == key):
        key_file.unlink(missing_ok=True)
        p = subprocess.run(cmd, check=False, capture_output=True, text=True)
        (out_dir / f"{target}.compile.log").write_text(p.stdout + p.stderr)
        if p.returncode != 0:
            binary.unlink(missing_ok=True)
            r.detail = f"does not compile: {_first_error(p.stderr)}"
            return r
        key_file.write_text(key)
    r.compiled = True

    run, r.runner = run_command(target, binary)
    if run is None:
        r.detail = "compiled only (no way to run it on this host)"
        return r
    nonce = zigtest.new_nonce()
    p = subprocess.run(
        run, check=False, capture_output=True, text=True, env=zigtest.env_with(nonce)
    )
    out = p.stdout + p.stderr
    (out_dir / f"{target}.run.log").write_text(out)
    r.ran = True
    r.passed = p.returncode == 0 and zigtest.completed(out, cases, nonce)
    if p.returncode == 0 and not r.passed:
        r.detail = "exited before replaying every case"
    elif not r.passed:
        summary = next((ln for ln in out.splitlines() if "mismatches" in ln), "")
        r.detail = summary.strip() or f"exit code {p.returncode}"
    return r


def check(m: Manifest, cases: list[dict]) -> list[TargetResult]:
    out_dir = m.evidence_dir / "xarch"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "cases.bin").write_bytes(zigtest.encode_cases(m, cases, with_results=True))
    test_file = out_dir / "replay_test.zig"
    test_file.write_text(zigtest.replay_test(m))
    with ThreadPoolExecutor() as pool:
        return list(pool.map(lambda t: check_target(m, t, test_file, out_dir, cases), m.targets))


def summarize(results: list[TargetResult], require_run: bool) -> tuple[bool, str]:
    failed = [r for r in results if not r.compiled or (r.ran and not r.passed)]
    unrun = [r for r in results if r.compiled and not r.ran]
    ran = [f"{r.target} ({r.runner})" for r in results if r.ran and r.passed]
    parts = [f"{r.target}: {r.detail}" for r in failed]
    if ran:
        parts.append("ran: " + ", ".join(ran))
    if unrun:
        hint = "install qemu-user or start Docker to run them"
        parts.append("compiled only: " + ", ".join(r.target for r in unrun) + f" ({hint})")
    passed = not failed and not (require_run and unrun)
    return passed, "; ".join(parts)
