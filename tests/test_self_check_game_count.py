"""Self-check must use the actual played map count, not the BO ceiling."""

from __future__ import annotations

import json

import vps_intel_pipeline as V
import vps_self_check as S


def test_hupu_score_state_uses_explicit_out_biz_key(tmp_path, monkeypatch) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "hupu_esports_schedule.json").write_text(
        json.dumps({
            "matches": [{
                "match_id": "different-id",
                "hupu_match_id": "different-id",
                "score_item_key": {"out_biz_no": "39371"},
                "scores": ["1", "2"],
                "status": "completed",
                "winner_member_id": "winner",
            }]
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(V, "ROOT", tmp_path)
    played, completed = V._hupu_score_state({
        "id": "cs2-imp11-pv-2026-11-29",
        "hupu_score_out_biz_no": "39371",
    })
    assert played == 3
    assert completed is True


def test_self_check_does_not_expect_tail_games_after_2_0(tmp_path, monkeypatch) -> None:
    reports = tmp_path / "reports"
    reports.mkdir()
    monkeypatch.setattr(V, "REPORTS", reports)
    monkeypatch.setattr(V, "STATE_DIR", tmp_path / "state")
    V.STATE_DIR.mkdir()

    teams = ["FUT Esports", "Astralis"]
    stem = "intel_danmu_FUT Esports-Astralis_2026-11-29"
    (reports / f"{stem}_pre.html").write_text("pre", encoding="utf-8")
    (reports / f"{stem}.html").write_text("full", encoding="utf-8")
    for gi in (1, 2):
        for phase in ("bp", "mid", "end"):
            (reports / f"{stem}_g{gi}_{phase}.html").write_text("node", encoding="utf-8")

    nodes = S.has_nodes(teams, "2026-11-29", max_games=2)
    assert nodes == {
        "pre": True,
        "g1_bp": True,
        "g1_mid": True,
        "g1_end": True,
        "g2_bp": True,
        "g2_mid": True,
        "g2_end": True,
        "full": True,
    }
