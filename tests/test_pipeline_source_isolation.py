"""The regular pipeline must re-apply source isolation after node generation."""

from __future__ import annotations

import vps_intel_pipeline as V


def test_run_source_isolation_uses_requested_date_and_applies() -> None:
    calls: list[tuple[str, bool]] = []

    def fake_quarantine(root, date, apply=True):
        calls.append((date, apply))
        return {"affected_matches": 2}

    original = V.audit_shared_slices.quarantine
    V.audit_shared_slices.quarantine = fake_quarantine
    try:
        report = V.run_source_isolation("2026-11-29")
    finally:
        V.audit_shared_slices.quarantine = original

    assert calls == [("2026-11-29", True)]
    assert report["affected_matches"] == 2


def test_run_source_isolation_defaults_to_beijing_date(monkeypatch) -> None:
    calls: list[tuple[str, bool]] = []

    def fake_quarantine(root, date, apply=True):
        calls.append((date, apply))
        return {"affected_matches": 0}

    monkeypatch.setattr(V.audit_shared_slices, "quarantine", fake_quarantine)
    V.run_source_isolation()

    assert len(calls) == 1
    assert calls[0][1] is True
    assert len(calls[0][0]) == 10
