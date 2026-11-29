"""Regression tests for safe team-name accumulation."""

from __future__ import annotations

import accumulate_team_intel as A
from pathlib import Path


def test_registered_team_id_uses_exact_alias_not_substring() -> None:
    registry = {
        "teams": [
            {"id": "al", "abbr": "AL", "full": "Anyone's Legend", "aliases": []},
            {"id": "ef", "abbr": "EF", "full": "Eternal Fire", "aliases": ["ef"]},
        ]
    }
    assert A.registered_team_id(registry, "Eternal Fire") == "ef"
    assert A.registered_team_id(registry, "Nemiga") is None
    assert A.team_id(registry, "Nemiga") == "nemiga"


def test_current_bj_date_is_iso() -> None:
    value = A.current_bj_date()
    assert len(value) == 10
    assert value[4] == "-" and value[7] == "-"


def test_new_registered_team_is_appended_to_team_library(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "docs/data/intel").mkdir(parents=True)
    (tmp_path / "runtime/vps_intel").mkdir(parents=True)
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "docs/data/intel/team_names.json").write_text(
        '{"teams":[{"id":"ef","abbr":"EF","full":"Eternal Fire","aliases":[]}]}',
        encoding="utf-8",
    )
    (tmp_path / "docs/data/intel/matches.json").write_text(
        '{"matches":[{"id":"m1","date":"2026-11-29","teams":["Eternal Fire","Lynn Vision"],'
        '"league":"CS2","result_inferred":"Eternal Fire 胜（Polymarket 结算）"}]}',
        encoding="utf-8",
    )
    (tmp_path / "docs/data/intel/teams.json").write_text('{"teams":[]}', encoding="utf-8")
    (tmp_path / "runtime/vps_intel/m1_g1_intel.json").write_text(
        '{"teams":{"Eternal Fire":{"mentions":3,"pos":1,"neg":0}}}',
        encoding="utf-8",
    )
    (tmp_path / "runtime/accumulated_matches.json").write_text('{"accumulated":[]}', encoding="utf-8")
    (tmp_path / "knowledge/TEAM_PROFILES.md").write_text("# Team Profiles\n", encoding="utf-8")
    monkeypatch.setattr(A, "current_bj_date", lambda: "2026-11-30")
    monkeypatch.setattr("sys.argv", ["accumulate_team_intel.py", "--root", str(tmp_path), "--date", "2026-11-29"])
    assert A.main() == 0
    saved = __import__("json").loads((tmp_path / "docs/data/intel/teams.json").read_text())
    assert {team["id"] for team in saved["teams"]} == {"ef", "lynnvision"}
