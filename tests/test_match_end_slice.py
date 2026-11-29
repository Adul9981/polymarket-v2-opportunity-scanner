"""Full-match slices must stop at the final real game-end node."""

from __future__ import annotations

import json

import vps_intel_pipeline as V


def test_match_end_iso_uses_latest_real_end(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(V, "STATE_DIR", tmp_path)
    for gi, stamp in ((1, "2026-11-29T11:00:00+00:00"), (2, "2026-11-29T12:00:00+00:00")):
        (tmp_path / f"m_g{gi}_end.json").write_text(
            json.dumps({"generated_at": stamp}), encoding="utf-8"
        )
    assert V.match_end_iso("m", 3) == "2026-11-29T12:00:00+00:00"


def test_match_end_iso_empty_without_nodes(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(V, "STATE_DIR", tmp_path)
    assert V.match_end_iso("missing", 3) == ""
