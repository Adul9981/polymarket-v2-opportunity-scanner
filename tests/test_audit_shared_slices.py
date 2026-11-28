"""Regression tests for cross-match slice attribution safeguards."""

from __future__ import annotations

import json
from pathlib import Path

from audit_shared_slices import BANNER_MARKER, find_shared_slices, quarantine


def test_shared_slices_are_detected_and_banner_is_idempotent(tmp_path: Path) -> None:
    slices = tmp_path / "data" / "intel_slices"
    slices.mkdir(parents=True)
    (slices / "cs2-a-b-2026-11-28_g1_mid.jsonl").write_text(
        '{"text":"same"}\n', encoding="utf-8"
    )
    (slices / "cs2-c-d-2026-11-28_g1_mid.jsonl").write_text(
        '{"text":"same"}\n', encoding="utf-8"
    )
    (slices / "cs2-e-f-2026-11-28_g1_mid.jsonl").write_text(
        '{"text":"different"}\n', encoding="utf-8"
    )
    found = find_shared_slices(tmp_path, "2026-11-28")
    assert set(found) == {"cs2-a-b-2026-11-28", "cs2-c-d-2026-11-28"}

    reports = tmp_path / "reports"
    state = tmp_path / "runtime" / "vps_intel"
    reports.mkdir()
    state.mkdir(parents=True)
    for match_id in found:
        page = reports / f"{match_id}.html"
        page.write_text("<html><body><p>report</p></body></html>", encoding="utf-8")
        (state / f"{match_id}.json").write_text(
            json.dumps({"report": str(page)}), encoding="utf-8"
        )
    lib = tmp_path / "docs" / "data" / "intel"
    lib.mkdir(parents=True)
    (lib / "matches.json").write_text(
        json.dumps({"matches": [{"id": "cs2-a-b-2026-11-28"}]}),
        encoding="utf-8",
    )

    first = quarantine(tmp_path, "2026-11-28")
    second = quarantine(tmp_path, "2026-11-28")
    assert first["affected_matches"] == 2
    assert len(first["pages_updated"]) == 2
    assert second["pages_updated"] == []
    page = (reports / "cs2-a-b-2026-11-28.html").read_text(encoding="utf-8")
    assert BANNER_MARKER in page
    assert page.index(BANNER_MARKER) < page.index("report")
