"""Shared test helpers."""

from __future__ import annotations

from pathlib import Path


def native_only(manifest_path: Path) -> Path:
    """Limit the cross-arch check to the host: test_xarch.py covers the other targets."""
    text = manifest_path.read_text()
    manifest_path.write_text(
        text.replace("[verification]\n", '[verification]\ntargets = ["native"]\n')
    )
    return manifest_path
