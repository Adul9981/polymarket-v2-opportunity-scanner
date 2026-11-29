"""Regression tests for final-result visibility on generated pages."""

from __future__ import annotations

from pathlib import Path

from inject_official_results import inject, result_block


def test_result_follows_quarantine_alert() -> None:
    page = (
        '<html><body><div data-quality="data-quality=shared-source">alert</div>'
        '<section class="card">body</section></body></html>'
    )
    block = result_block(["G2", "NIP"], "G2 胜（Polymarket 结算）", "G2 1–0 NIP")
    path = Path("/tmp/test_official_result.html")
    path.write_text(page, encoding="utf-8")
    assert inject(path, block) is True
    out = path.read_text(encoding="utf-8")
    assert out.index("data-quality") < out.index("data-official-result")
    assert "G2 1–0 NIP" in out
