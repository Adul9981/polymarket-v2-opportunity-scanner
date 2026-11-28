#!/usr/bin/env python3
"""Detect cross-match slice reuse and quarantine affected intel pages.

The CS2 collector can receive multiple simultaneous matches through the same
small set of streams. When ``league_files`` cannot attribute a room to one
match, two matches may end up with byte-identical slices. Match results remain
usable, but danmaku conclusions from those slices must not be presented as
match-specific facts.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

DEFAULT_ROOT = Path("/opt/danmu-intel")
BANNER_MARKER = "data-quality=shared-source"
PHASES = ("bp", "mid", "end", "situation")


def _digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def find_shared_slices(root: Path, date: str) -> dict[str, dict[str, Any]]:
    """Return affected match ids -> duplicate phases and peer match ids."""
    by_hash: dict[tuple[str, str], set[str]] = defaultdict(set)
    match_ids = {
        path.stem
        for path in (root / "runtime" / "vps_intel").glob("*.json")
        if "_g" not in path.stem and not path.stem.endswith("_intel")
        and _state_date(path) == date
    }
    for match_id in match_ids:
        paths = (root / "data" / "intel_slices").glob(f"{match_id}_g*.jsonl")
        for path in paths:
            stem = path.name[: -len(".jsonl")]
            phase = stem.rsplit("_", 1)[-1]
            if phase not in PHASES:
                continue
            match_id = stem.rsplit("_g", 1)[0]
            by_hash[(phase, _digest(path))].add(match_id)
    # Fallback for deployments without state metadata.
    if not match_ids:
        for path in (root / "data" / "intel_slices").glob(f"*{date}_g*.jsonl"):
            stem = path.name[: -len(".jsonl")]
            phase = stem.rsplit("_", 1)[-1]
            if phase not in PHASES:
                continue
            match_id = stem.rsplit("_g", 1)[0]
            by_hash[(phase, _digest(path))].add(match_id)

    affected: dict[str, dict[str, Any]] = {}
    for (phase, digest), match_ids in by_hash.items():
        if len(match_ids) < 2:
            continue
        for match_id in match_ids:
            item = affected.setdefault(
                match_id,
                {"phases": set(), "peers": set(), "hashes": []},
            )
            item["phases"].add(phase)
            item["peers"].update(match_ids - {match_id})
            item["hashes"].append({"phase": phase, "sha256": digest})
    return affected


def _state_date(path: Path) -> str:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str(state.get("date") or "")


def _reports_for_match(root: Path, match_id: str) -> list[Path]:
    paths: set[Path] = set()
    for state_path in (root / "runtime" / "vps_intel").glob(f"{match_id}*.json"):
        if state_path.name.endswith("_intel.json"):
            continue
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        report = str(state.get("report") or "")
        if report:
            path = Path(report)
            if not path.is_absolute():
                path = root / path
            if path.exists():
                paths.add(path)
    return sorted(paths)


def _banner(peers: set[str], phases: set[str]) -> str:
    peer_text = "、".join(sorted(peers)) or "-"
    phase_text = "/".join(sorted(phases))
    return (
        f'\n<div data-quality="{BANNER_MARKER}" '
        'style="max-width:1020px;margin:16px auto;padding:13px 16px;'
        "border:1px solid #f0b44c;border-radius:12px;background:#fff8e8;"
        'color:#6b4b0f;font:14px/1.6 -apple-system,BlinkMacSystemFont,'
        "'PingFang SC',sans-serif\">"
        "<b>数据隔离告警：</b>本场弹幕切片与以下比赛完全相同，"
        "当前无法证明这些弹幕只属于本场。赛事结果仍以 Polymarket 结算为准，"
        "但本页弹幕结论只能作留痕，不应据此交易。"
        f"<br>重叠比赛：{html.escape(peer_text)} · 重叠阶段：{html.escape(phase_text)}"
        "</div>\n"
    )


def inject_banner(path: Path, peers: set[str], phases: set[str]) -> bool:
    text = path.read_text(encoding="utf-8", errors="ignore")
    # Remove an older bottom-of-page banner before relocating the alert to the
    # first screen. This also keeps repeated audit runs idempotent.
    cleaned = re.sub(
        r'\n?<div data-quality="data-quality=shared-source".*?</div>\n?',
        "\n",
        text,
        flags=re.S,
    )
    body = re.search(r"<body[^>]*>", cleaned, re.I)
    if not body:
        return False
    new = cleaned[:body.end()] + _banner(peers, phases) + cleaned[body.end():]
    if new == text:
        return False
    path.write_text(new, encoding="utf-8")
    return True


def annotate_matches(root: Path, affected: dict[str, dict[str, Any]], date: str) -> int:
    path = root / "docs" / "data" / "intel" / "matches.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    changed = 0
    for match in data.get("matches", []):
        match_id = str(match.get("id") or match.get("event_slug") or "")
        item = affected.get(match_id)
        if not item:
            continue
        quality = {
            "status": "shared_source",
            "use": "quarantined_for_trading",
            "date": date,
            "peers": sorted(item["peers"]),
            "phases": sorted(item["phases"]),
        }
        if match.get("intel_quality") != quality:
            match["intel_quality"] = quality
            changed += 1
    if changed:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return changed


def quarantine(root: Path, date: str, apply: bool = True) -> dict[str, Any]:
    found = find_shared_slices(root, date)
    page_updates: list[str] = []
    for match_id, item in found.items():
        if not apply:
            continue
        for report in _reports_for_match(root, match_id):
            if inject_banner(report, item["peers"], item["phases"]):
                page_updates.append(str(report))
    match_updates = annotate_matches(root, found, date) if apply else 0
    report = {
        "date": date,
        "affected_matches": len(found),
        "affected": {
            match_id: {
                "peers": sorted(item["peers"]),
                "phases": sorted(item["phases"]),
                "hashes": item["hashes"],
            }
            for match_id, item in sorted(found.items())
        },
        "pages_updated": page_updates,
        "matches_updated": match_updates,
    }
    if apply:
        out = root / "runtime" / "vps_intel" / f"source_isolation_{date}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--date", required=True)
    ap.add_argument("--check", action="store_true", help="detect only; do not modify pages")
    args = ap.parse_args()
    result = quarantine(Path(args.root), args.date, apply=not args.check)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["affected_matches"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
