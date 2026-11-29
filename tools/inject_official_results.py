#!/usr/bin/env python3
"""Inject the settled result into every generated page for one match day.

Pages are generated near match end, before the settlement backfill may be
available. This adds a small authoritative result strip at the top while
preserving the original danmaku snapshot and any data-quality warning.
"""

from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path
from typing import Any

import fetch_hupu_player_ratings as hupu

DEFAULT_ROOT = Path("/opt/danmu-intel")
MARKER = 'data-official-result="polymarket"'


def _score_text(home: str, away: str, teams: list[str], score: dict[str, Any] | None) -> str:
    if not score:
        return ""
    try:
        left, right = int(score.get("home")), int(score.get("away"))
    except (TypeError, ValueError):
        return ""
    home_name = str(score.get("home_name") or "")
    away_name = str(score.get("away_name") or "")
    if hupu._canon_team(home_name) == hupu._canon_team(teams[1]) and hupu._canon_team(away_name) == hupu._canon_team(teams[0]):
        left, right = right, left
    return f"{html.escape(teams[0])} {left}–{right} {html.escape(teams[1])}"


def result_block(teams: list[str], result: str, score_text: str) -> str:
    score = f" · {score_text}" if score_text else ""
    return (
        f'\n<div {MARKER} style="max-width:1020px;margin:14px auto;padding:13px 16px;'
        "border:1px solid #9bcfb2;border-radius:12px;background:#eef9f2;"
        'color:#14532d;font:14px/1.6 -apple-system,BlinkMacSystemFont,'
        "'PingFang SC',sans-serif\">"
        "<b>最终赛果（Polymarket 结算）：</b>"
        f"{html.escape(result)}{score}"
        "<br><span style=\"font-size:12px;color:#3f6b50\">"
        "这是本页赛果的最终仲裁；正文是生成时的弹幕快照，早于结算的“待官方”措辞以此条为准。"
        "</span></div>\n"
    )


def inject(path: Path, block: str) -> bool:
    text = path.read_text(encoding="utf-8", errors="ignore")
    cleaned = re.sub(
        r'\n?<div data-official-result="polymarket".*?</div>\n?',
        "\n",
        text,
        flags=re.S,
    )
    # Keep a data-quality quarantine alert first; otherwise place result at top.
    quality = re.search(
        r'<div data-quality="data-quality=shared-source".*?</div>',
        cleaned,
        flags=re.S,
    )
    if quality:
        pos = quality.end()
    else:
        body = re.search(r"<body[^>]*>", cleaned, re.I)
        if not body:
            return False
        pos = body.end()
    new = cleaned[:pos] + block + cleaned[pos:]
    if new == text:
        return False
    path.write_text(new, encoding="utf-8")
    return True


def apply_day(root: Path, date: str) -> dict[str, Any]:
    matches = json.loads((root / "docs" / "data" / "intel" / "matches.json").read_text(encoding="utf-8")).get("matches", [])
    today = json.loads((root / "data" / "matches_today.json").read_text(encoding="utf-8")).get("matches", [])
    current = {str(m.get("id")): m for m in today}
    updated: list[str] = []
    missing: list[str] = []
    for match in matches:
        mid = str(match.get("id") or "")
        if match.get("date") != date or not mid:
            continue
        teams = [str(x) for x in match.get("teams") or []]
        if len(teams) != 2:
            continue
        state_path = root / "runtime" / "vps_intel" / f"{mid}.json"
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            missing.append(mid)
            continue
        result = str(match.get("result_inferred") or "")
        details = current.get(mid) or {}
        score = None
        key = str(details.get("hupu_score_out_biz_no") or "")
        if key:
            try:
                score = hupu.fetch_match_score(
                    key,
                    str(details.get("hupu_score_out_biz_type") or "common_sports_first"),
                )
            except Exception:  # noqa: BLE001 - optional exact score
                score = None
        block = result_block(teams, result, _score_text(teams[0], teams[1], teams, score))
        pages = {
            Path(str(state.get("report") or "")),
            *(
                Path(str((json.loads(p.read_text(encoding="utf-8")).get("report") or "")))
                for p in (root / "runtime" / "vps_intel").glob(f"{mid}_g*.json")
                if not p.name.endswith("_intel.json") and not p.name.endswith("_lineup.json")
            ),
        }
        for page in pages:
            if page.exists() and inject(page, block):
                updated.append(str(page))
    return {"date": date, "pages_updated": updated, "missing_full_state": missing}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    print(json.dumps(apply_day(Path(args.root), args.date), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
