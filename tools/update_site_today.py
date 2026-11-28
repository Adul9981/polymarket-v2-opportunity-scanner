#!/usr/bin/env python3
"""Generate the danmu-intel site's auto "today matches" page.

Reads runtime/watchlist_events.json (latest live scan) and
docs/data/intel/matches.json (confirmed event_slug entries), writes
runtime/intel_today.json + <site>/intel/today.html with Polymarket market links.

Usage:
  python3 tools/update_site_today.py --date 2026-08-23
"""

from __future__ import annotations

import argparse
import datetime
import html
import json
import re
import subprocess
import sys
import time
from datetime import datetime as dt_fmt, timedelta, timezone
from pathlib import Path

from match_status import match_status


PREMATCH_JSON = Path("reports/intel_prematch.json")
TEAM_ALIASES = {
    "nip": "ninjas in pyjamas",
    "ninjas in pyjamas": "ninjas in pyjamas",
    "liquid": "team liquid",
    "team liquid": "team liquid",
    "9z": "9z team",
    "9z team": "9z team",
    "dendele": "dendele cs",
    "dendele cs": "dendele cs",
    "aurora": "aurora gaming",
    "aurora gaming": "aurora gaming",
    "lgd": "lgd gaming",
    "lgd gaming": "lgd gaming",
    "navi": "natus vincere",
    "natus vincere": "natus vincere",
    "spirit": "team spirit",
    "team spirit": "team spirit",
    "falcons": "team falcons",
    "team falcons": "team falcons",
    "vitality": "team vitality",
    "team vitality": "team vitality",
    "1win": "1win",
    "the one": "1win",
    "mongolz": "mongolz",
    "the mongolz": "mongolz",
    "themongolz": "mongolz",
    "parivision": "pvision",
    "pvision": "pvision",
}


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def fmt_time(iso: str) -> str:
    if not iso:
        return ""
    try:
        dt = dt_fmt.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return iso[:16]
    dt = dt.astimezone(timezone(timedelta(hours=8)))
    return dt.strftime("%m-%d %H:%M")


def bj_date_of(start_raw: str, slug: str = "") -> str:
    """开赛时间的北京时间日期（今日/明日一律按 +8 时区分桶）。

    教训 2026-08-26：页面曾按服务器 UTC 日期生成，北京时间 08-26 时
    页面仍显示 08-25；今日页的"今日"必须用北京时间。
    """
    if start_raw:
        try:
            dt = dt_fmt.fromisoformat(str(start_raw).replace("Z", "+00:00"))
            return dt.astimezone(timezone(timedelta(hours=8))).date().isoformat()
        except ValueError:
            pass
    m = re.search(r"-(\d{4}-\d{2}-\d{2})$", slug or "")
    if m:
        return m.group(1)
    return ""


def recent_intel_dates(date: str, lookback_days: int = 1) -> set[str]:
    """Dates whose finished intel should still appear on the current page.

    Beijing schedules can cross midnight (for example a CS2 match starts late
    on the previous calendar day and its final report is produced after 00:00).
    Keep the previous day in the "today intel" section so those reports do not
    disappear until the next day's matches have started.
    """
    try:
        current = dt_fmt.fromisoformat(str(date)).date()
    except ValueError:
        return {str(date)}
    return {
        (current - timedelta(days=offset)).isoformat()
        for offset in range(max(0, lookback_days) + 1)
    }


def actual_start_dates(path: Path) -> dict[str, str]:
    """Map match ids to their real Beijing start date.

    Event slugs occasionally use the organizer's local date (for example an
    event ending in ``-2026-11-27`` while its Polymarket ``gameStartTime`` is
    ``2026-11-28``). The site's play-day grouping must use the real start time.
    """
    out: dict[str, str] = {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    rows = data.get("matches", []) if isinstance(data, dict) else []
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        out[str(row["id"])] = bj_date_of(
            str(row.get("start_time") or ""),
            str(row.get("event_slug") or row.get("id") or ""),
        )
    # Historical event slugs may use the organizer's date. The pipeline state
    # carries the actual play date and fills that gap after matches_today rolls.
    root = path.parent.parent if path.parent.name == "data" else path.parent
    state_dir = root / "runtime" / "vps_intel"
    for state_path in state_dir.glob("*.json"):
        if "_g" in state_path.stem or state_path.stem.endswith("_intel"):
            continue
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        match_id = str(state.get("match") or state_path.stem)
        play_date = str(state.get("date") or "")
        if play_date:
            out[match_id] = play_date
    return out


def split_teams(title: str) -> tuple[str, str] | None:
    """从标题拆出对阵双方（容忍 'LoL:'/'Counter-Strike:' 前缀与
    '(BO5)'/' - LPL Playoffs' 后缀）。模块级便于回归测试。"""
    mm = re.search(r"\s+vs\s+", title or "", re.I)
    if not mm:
        return None
    left = title[: mm.start()]
    right = title[mm.end():]
    # 右侧队伍：到括号 / 破折号即止
    right = re.split(r"\s*[\(（\-\u2013\u2014]\s*", right, maxsplit=1)[0].strip()
    # 左侧队伍：取最后一个冒号 / 破折号之后的片段
    left = re.split(r"(?:\s+[—\-–]\s+|[:：]\s+)", left)[-1].strip()
    if not left or not right:
        return None
    return left, right


def refresh_hupu_cache(path: Path, max_age_sec: int = 300) -> bool:
    """虎扑缓存 >5 分钟即后台刷新一次（失败保留旧缓存，不影响页面）。"""
    try:
        if path.exists():
            age = time.time() - path.stat().st_mtime
            if age < max_age_sec:
                return True
        script = Path(__file__).resolve().parent / "fetch_hupu_esports.py"
        if not script.exists():
            return False
        r = subprocess.run(
            [sys.executable, str(script), "--out", str(path)],
            capture_output=True,
            text=True,
            timeout=90,
        )
        return r.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def refresh_official_cache(path: Path, date: str, max_age_sec: int = 600) -> bool:
    """官方 Riot LoL 赛程缓存 >10 分钟即刷新（失败保留旧缓存）。"""
    try:
        if path.exists() and time.time() - path.stat().st_mtime < max_age_sec:
            return True
        script = Path(__file__).resolve().parent / "fetch_official_lol_schedule.py"
        if not script.exists():
            return False
        r = subprocess.run(
            [sys.executable, str(script), "--date", date, "--out", str(path)],
            capture_output=True,
            text=True,
            timeout=90,
        )
        return r.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def league_of(title: str) -> str:
    t = title.lower()
    if t.startswith("lol:"):
        for lg in ("LPL", "LCK", "LEC", "LCP", "LCS"):
            if lg.lower() in t:
                return lg
        return "LoL"
    if "dota 2:" in t or t.startswith("dota2"):
        return "Dota2"
    if t.startswith("counter-strike:"):
        return "CS2"
    if t.startswith("valorant:"):
        return "Valorant"
    return "-"


def _prematch_key(names: list[str]) -> tuple[str, str]:
    """Stable team-pair key tolerant of punctuation and casing."""
    def norm(value: str) -> str:
        value = html.unescape(str(value or "")).lower()
        value = TEAM_ALIASES.get(value.strip(), value)
        value = re.sub(r"\b(?:esports?|gaming|team)\b", " ", value)
        return re.sub(r"[^a-z0-9]+", "", value)

    left, right = (norm(names[0]), norm(names[1]))
    return (min(left, right), max(left, right))


def resolve_schedule_teams(row: dict, schedule_rows: list[dict], date: str) -> list[str] | None:
    """Map a provider fixture to the current Polymarket display names.

    Provider feeds can lag a roster/team rename (Stake still used ``1win`` and
    ``PARIVISION`` while Polymarket showed ``THE ONE`` and ``PVISION``). Match
    by normalized team-pair aliases and show the Polymarket-facing names.
    """
    teams = [str(name) for name in row.get("teams") or []]
    if len(teams) != 2:
        return None
    wanted = _prematch_key(teams)
    for sched in schedule_rows:
        if bj_date_of(str(sched.get("start_raw") or ""), str(sched.get("slug") or "")) != date:
            continue
        current = split_teams(str(sched.get("title") or ""))
        if current and _prematch_key(list(current)) == wanted:
            return list(current)
    return None


def load_prematch_index() -> tuple[dict[tuple[str, str], dict], list[dict]]:
    """Load the local AI pre-match snapshot and build lookup records.

    The list page uses Polymarket titles while the pre-match page uses the
    platform's team spelling. Exact normalized pair matching is preferred;
    callers can use ``prematch_for`` for a conservative fallback.
    """
    if not PREMATCH_JSON.exists():
        return {}, []
    try:
        data = json.loads(PREMATCH_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}, []
    fixtures = [row for row in data.get("fixtures") or [] if isinstance(row, dict)]
    index: dict[tuple[str, str], dict] = {}
    for row in fixtures:
        teams = row.get("teams") or []
        if len(teams) != 2:
            continue
        item = dict(row)
        item["_prematch_date"] = str(row.get("date_bj") or "")
        item["_prematch_key"] = _prematch_key(teams)
        detail = str(row.get("detail_url") or "")
        if not detail:
            detail = "intel_prematch.html"
        item["_prematch_href"] = detail
        index[item["_prematch_key"]] = item
    return index, fixtures


def prematch_for(
    title: str,
    date: str,
    index: dict[tuple[str, str], dict],
    fixtures: list[dict],
) -> dict | None:
    teams = split_teams(title)
    if not teams:
        return None
    wanted = _prematch_key(list(teams))
    exact = index.get(wanted)
    if exact:
        return exact
    # Conservative fallback for common suffix differences (e.g. "Gaming").
    wanted_words = [
        set(re.findall(r"[a-z0-9]+", item.lower()))
        for item in teams
    ]
    best: tuple[float, dict] | None = None
    for row in fixtures:
        if str(row.get("date_bj") or "") != date:
            continue
        candidates = [
            set(re.findall(r"[a-z0-9]+", str(name).lower()))
            for name in row.get("teams") or []
        ]
        if len(candidates) != 2:
            continue
        # Pair-wise token overlap; require both sides to have a meaningful hit.
        score = max(
            len(wanted_words[0] & candidates[0])
            + len(wanted_words[1] & candidates[1]),
            len(wanted_words[0] & candidates[1])
            + len(wanted_words[1] & candidates[0]),
        )
        if score >= 2 and (best is None or score > best[0]):
            best = (
                float(score),
                index.get(_prematch_key([str(name) for name in row.get("teams") or []]), row),
            )
    return index.get(_prematch_key(list(best[1].get("teams") or []))) if best else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    ap.add_argument("--watchlist", default="runtime/watchlist_events.json")
    ap.add_argument("--matches-json", default="docs/data/intel/matches.json")
    ap.add_argument(
        "--hupu-json",
        default="data/hupu_esports_schedule.json",
        help="虎扑热门比赛缓存（tools/fetch_hupu_esports.py 产出）",
    )
    ap.add_argument("--site-dir", default=".danmu_intel_site")
    args = ap.parse_args()

    prematch_index, prematch_fixtures = load_prematch_index()

    # 虎扑赛程缓存自动刷新（失败不阻塞今日页，最多沿用 5 分钟前的快照）
    hupu_cache = Path(args.hupu_json)
    if not refresh_hupu_cache(hupu_cache):
        print(f"[today] hupu cache unavailable/miss: {hupu_cache} (continue without)")

    rows: list[dict] = []
    rows_tomorrow: list[dict] = []
    tomorrow = (
        dt_fmt.fromisoformat(args.date).date() + timedelta(days=1)
    ).isoformat()
    # 作废场次排除（2026-08-26 固化，AGENTS 19 教训：Aurora-G2 混源整场作废，
    # 不得再出现在今日页/明日预告/统计）
    voided_slugs: set[str] = set()
    mj_v = Path(args.matches_json)
    if mj_v.exists():
        try:
            for _m in json.loads(mj_v.read_text(encoding="utf-8")).get("matches", []):
                if _m.get("intel_voided"):
                    voided_slugs.add(_m.get("slug") or _m.get("id") or "")
        except Exception:  # noqa: BLE001
            pass
    wl = Path(args.watchlist)
    if wl.exists():
        data = json.loads(wl.read_text(encoding="utf-8"))
        items = data if isinstance(data, list) else data.get("events", data.get("items", []))
        for e in items:
            slug = e.get("slug", "")
            if slug in voided_slugs:
                continue
            start = e.get("start_time") or e.get("startDate") or e.get("start_date") or ""
            d = bj_date_of(start, slug)
            # 只放「今天开赛」的场次；昨天跨日仍在进行的场次仅在实时未结束时保留
            # （教训：今日页曾混入 08-23/08-24 已结束旧比赛，违反"清清爽爽"原则）
            is_today = d == args.date
            end_raw = e.get("end_time", e.get("end_date", "")) or ""
            end_dt = None
            if end_raw:
                try:
                    end_dt = dt_fmt.fromisoformat(end_raw.replace("Z", "+00:00"))
                except ValueError:
                    end_dt = None
            still_live = (
                str(e.get("time_status", "")).lower()
                in ("started_recently_or_live", "live", "in_progress")
                and end_dt is not None
                and end_dt >= dt_fmt.now(datetime.timezone.utc)
            )
            # 2026-08-31：跨午夜保护——凌晨（近 8 小时）开赛的场次即使按
            # 扫描时间归到"昨天"，只要尚未结束，仍显示在今日页
            # （教训：LEC GX-FNC 00:30 CST 开赛，扫描 start 偏差 45 分钟
            # 被归到昨日，今日页漏掉）。
            start_dt = None
            if start:
                try:
                    start_dt = dt_fmt.fromisoformat(start.replace("Z", "+00:00"))
                except ValueError:
                    start_dt = None
            recent_start = (
                start_dt is not None
                and 0 <= (dt_fmt.now(datetime.timezone.utc) - start_dt).total_seconds() <= 8 * 3600
                and (end_dt is None or end_dt >= dt_fmt.now(datetime.timezone.utc))
            )
            if slug and (is_today or still_live or recent_start):
                title = e.get("title", e.get("name", "-"))
                lg = league_of(title)
                if lg == "LCS":
                    continue  # 用户指定：英雄联盟只看 LCK / LPL / LEC，不要 LCS
                row = {
                    "league": lg,
                    "title": title,
                    "slug": slug,
                    "date": d,
                    "time": fmt_time(start),
                    "status": e.get("time_status", ""),
                    "start_raw": start,
                    "end_raw": e.get("end_time", e.get("end_date", "")),
                }
                rows.append(row)
            elif slug and d == tomorrow and str(e.get("time_status", "")).lower() in (
                "upcoming_within_window", "upcoming",
            ):
                title = e.get("title", e.get("name", "-"))
                lg = league_of(title)
                if lg == "LCS":
                    continue
                rows_tomorrow.append(
                    {
                        "league": lg,
                        "title": title,
                        "slug": slug,
                        "date": d,
                        "time": fmt_time(start),
                        "status": e.get("time_status", ""),
                        "start_raw": start,
                        "end_raw": e.get("end_time", e.get("end_date", "")),
                    }
                )
    mj = Path(args.matches_json)
    if mj.exists():
        md = json.loads(mj.read_text(encoding="utf-8"))
        for m in md.get("matches", []):
            if m.get("intel_voided"):
                continue  # 作废场次不进入今日页/明日预告（2026-08-26，AGENTS 19）
            if m.get("date") == args.date and m.get("event_slug"):
                slug = m.get("event_slug", "")
                if slug and slug in {r.get("slug", "") for r in rows}:
                    continue  # 已在 watchlist 中出现，避免重复行（教训 2026-08-26）
                rows.append(
                    {
                        "league": m.get("league", "-"),
                        "title": " vs ".join(m.get("teams", [])) or m.get("id"),
                        "slug": slug,
                        "date": args.date,
                        "time": "",
                        "status": "",
                        "start_raw": "",
                        "end_raw": "",
                    }
                )

    def parse_dt(iso: str):
        if not iso:
            return None
        try:
            return datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(
                timezone(timedelta(hours=8))
            )
        except ValueError:
            return None

    now = datetime.datetime.now(timezone(timedelta(hours=8)))
    site_dir = Path(args.site_dir)
    site_dir.mkdir(parents=True, exist_ok=True)

    def short_title(title: str) -> str:
        m = re.search(r":\s*(.+?)\s*-\s*", title or "")
        return (m.group(1).strip() if m else title).strip()

    def via_suffix() -> str:
        try:
            code = json.loads(
                Path("config/affiliate.json").read_text(encoding="utf-8")
            ).get("polymarket_via", "")
            return f"?via={code}" if code else ""
        except Exception:  # noqa: BLE001
            return ""

    def market_link(slug: str, r: dict | None = None) -> str:
        if not slug:
            return ""
        # 官方补漏场次（无 Polymarket 快照）不挂市场链接（2026-09-10）
        if r is not None and r.get("_official") and not r.get("_polymarket_known"):
            return ""
        return (
            f'<a class="b" href="https://polymarket.com/event/{esc(slug)}{via_suffix()}" '
            f'target="_blank" rel="noopener">市场 →</a>'
        )

    def status_of(r: dict) -> str:
        # Riot 官方补漏行直接采用官方 state（2026-09-10）
        if r.get("_official") and r.get("_official_result"):
            return "ended"
        if r.get("_official") and str(r.get("status", "")).lower() in (
            "unstarted", "未开始", "inprogress", "进行中", "completed", "已结束",
        ):
            return {
                "unstarted": "upcoming",
                "未开始": "upcoming",
                "inprogress": "live",
                "进行中": "live",
                "completed": "ended",
                "已结束": "ended",
            }.get(str(r["status"]).lower(), "upcoming")
        # 虎扑源状态直接采用：无 Polymarket 元数据的 CS2/LOL 热门场次不
        # 套 match_status 的"已开赛未结束"推断，避免把已结束标成进行中。
        if r.get("_hupu_status") in ("completed", "inProgress", "notStarted"):
            return {
                "completed": "ended",
                "inProgress": "live",
                "notStarted": "upcoming",
            }[r["_hupu_status"]]
        # 2026-08-27 固化：今日页状态优先采用 matches.json 权威状态
        # （教训：CS2 短队名 "9z" 等导致整场页匹配失败，MOUZ-9z 已结束
        # 却仍显示"未开始"；matches.json 由官方数据源回填，作为最高优先）。
        _, _m = match_info(r["title"], r.get("date", ""))
        if _m and _m.get("status") in ("已结束", "进行中", "未开始"):
            return {"已结束": "ended", "进行中": "live", "未开始": "upcoming"}[_m["status"]]
        return match_status(
            r.get("start_raw", ""), r.get("end_raw", ""), r.get("status", ""),
            r.get("title", ""), r.get("date", ""), now, site_dir / "intel",
        )

    # 结果与情报入口（按 teams 关联 matches.json）
    # 队伍名称归一化（2026-08-26 固化：统一用 team_names.json 的 abbr，
    # 避免 "KT Rolster" vs "KT"、"HANJIN BRION" vs "BRO" 匹配失败导致结果待回填）
    _abbr_map: dict[str, str] = {}
    _tn_path = Path("docs/data/intel/team_names.json")
    if _tn_path.exists():
        try:
            for _t in json.loads(_tn_path.read_text(encoding="utf-8")).get("teams", []):
                for _k in [_t.get("abbr", ""), _t.get("full", ""), *_t.get("aliases", [])]:
                    _abbr_map[str(_k).strip().lower()] = _t.get("abbr", str(_k))
        except Exception:  # noqa: BLE001
            pass

    def norm_team(name: str) -> str:
        return _abbr_map.get(str(name).strip().lower(), str(name).strip().lower())

    md_by_teams = {}
    md_list = []
    if mj.exists():
        md_list = json.loads(mj.read_text(encoding="utf-8")).get("matches", [])
        for m in md_list:
            teams = m.get("teams", [])
            if len(teams) == 2:
                md_by_teams[(m.get("date"), tuple(sorted(norm_team(t) for t in teams)))] = m

    def match_info(title: str, date: str) -> tuple[dict, dict | None]:
        pair = split_teams(title)
        if not pair:
            return {}, None
        teams = tuple(sorted((norm_team(pair[0]), norm_team(pair[1]))))
        m = md_by_teams.get((date, teams))
        return {}, m

    # ============ 虎扑赛程合并（2026-09-08 第二输入源） ============
    # 虎扑补 Polymarket 无市场但虎扑有热门的场次（教训：今日 CS2 被清单
    # 系统性漏掉）。只影响展示，不写 matches.json / matches_today.json。
    def _canon_key(r: dict) -> tuple:
        pair = split_teams(r.get("title", ""))
        if not pair:
            return ()
        # 只按对阵双方去重：同一场 LoL 比赛在 Polymarket 可能标 LPL、
        # 在虎扑标 LoL，联赛字段不同不应导致重复行。
        return tuple(sorted((norm_team(pair[0]), norm_team(pair[1]))))

    hupu_rows_added = 0
    hupu_tomorrow_added = 0
    if hupu_cache.exists():
        try:
            _hp = json.loads(hupu_cache.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            _hp = None
        if _hp:
            _seen = {_canon_key(r) for r in rows + rows_tomorrow if _canon_key(r)}
            for h in _hp.get("matches", []) or []:
                lg = h.get("league", "")
                teams = h.get("teams") or []
                if len(teams) != 2 or lg not in ("CS2", "LoL"):
                    continue
                if any(
                    "待定" in str(t) or str(t).lower() in ("tbd",)
                    for t in teams
                ):
                    continue  # 占位对阵不进今日页
                scores = h.get("scores") or ["-", "-"]
                row = {
                    "league": lg,
                    "title": f"{teams[0]} vs {teams[1]}",
                    "slug": "",
                    "date": h.get("date", ""),
                    "time": fmt_time(h.get("start_iso", "")),
                    "status": h.get("status_label", ""),
                    "start_raw": h.get("start_iso", ""),
                    "end_raw": "",
                    "_hupu_status": h.get("status", ""),
                    "_hupu_result": (
                        f"{scores[0]}:{scores[1]}"
                        if h.get("status") == "completed"
                        and all(str(s) not in ("", "-") for s in scores)
                        else ""
                    ),
                    "_hupu_stage": h.get("tournament", ""),
                    # 时间轴壳 id：match_<game>-hupu-<id>.html（与 matches_today.json 的
                    # id 一致）。虎扑行 slug 恒为空，但 pipeline 已为该场生成时间轴壳，
                    # 情报入口应优先指向壳（支持节点切换），否则直播中的比赛看不到入口
                    # （教训 2026-10-25：Spirit-TYLOO 直播中却无"情报 →"入口）。
                    "_hupu_shell": (
                        f"{h.get('business_id', '')}-hupu-{h.get('hupu_match_id', '')}"
                        if h.get("business_id") and h.get("hupu_match_id")
                        else ""
                    ),
                }
                key = _canon_key(row)
                if not key or key in _seen:
                    continue
                if row["date"] == args.date:
                    rows.append(row)
                    _seen.add(key)
                    hupu_rows_added += 1
                elif row["date"] == tomorrow and h.get("status") == "notStarted":
                    rows_tomorrow.append(row)
                    _seen.add(key)
                    hupu_tomorrow_added += 1

    # ============ Riot 官方 LoL 赛程合并（2026-09-10 第三输入源） ============
    # 补 LCK CL / LPL 等 Polymarket 无市场的官方场次（教训：09-09 NS vs DNS、
    # 09-10 前多场 LCK CL 未进今日页）。只影响展示；matches.json 登记仍由
    # vps 回填/export_today_matches 的 official 合并负责。
    official_cache = Path("runtime/official_lol_today.json")
    official_added = 0
    official_tomorrow_added = 0
    refresh_official_cache(official_cache, args.date)
    if official_cache.exists():
        try:
            _ol = json.loads(official_cache.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            _ol = None
        if _ol:
            _seen = {_canon_key(r) for r in rows + rows_tomorrow if _canon_key(r)}
            for om in _ol.get("matches", []) or []:
                teams = om.get("teams") or []
                if len(teams) != 2:
                    continue
                if any("待定" in str(t) or str(t).lower() in ("tbd",) for t in teams):
                    continue
                d = (om.get("start_time") or "")[:10]
                if d not in (args.date, tomorrow):
                    continue
                oslug = om.get("slug", "") or ""
                row = {
                    "league": om.get("league", "LoL"),
                    "title": f"{teams[0]} vs {teams[1]}",
                    "slug": oslug,
                    "date": d,
                    "time": fmt_time(om.get("start_time", "")),
                    "status": om.get("time_status", ""),
                    "start_raw": om.get("start_time", ""),
                    "end_raw": om.get("end_time", ""),
                    "_official": True,
                    "_official_result": (
                        om.get("result_inferred", "") if om.get("closed") else ""
                    ),
                }
                key = _canon_key(row)
                if not key:
                    continue
                if key in _seen:
                    # 同一场已有 Polymarket 行：保留市场/情报入口，但用官方
                    # 源补更精确的联赛名（LCK CL）与官方状态（2026-09-10）
                    for r0 in rows:
                        if _canon_key(r0) == key:
                            r0["_polymarket_known"] = True
                            if "LCK CL" in str(om.get("league", "")):
                                r0["league"] = om.get("league")
                            r0["_official"] = True
                            break
                    continue
                if d == args.date:
                    rows.append(row)
                    _seen.add(key)
                    official_added += 1
                elif d == tomorrow and not om.get("closed"):
                    rows_tomorrow.append(row)
                    _seen.add(key)
                    official_tomorrow_added += 1
    if official_added or official_tomorrow_added:
        print(
            f"[today] merged official riot rows: +{official_added} today, "
            f"+{official_tomorrow_added} tomorrow"
        )

    # The homepage consumes this snapshot directly. Preserve its link to the
    # matching pre-match detail page so a match row is actionable there too.
    for row in rows:
        prematch = prematch_for(
            row.get("title", ""),
            row.get("date", ""),
            prematch_index,
            prematch_fixtures,
        )
        if prematch:
            row["_prematch_href"] = prematch.get("_prematch_href") or ""

    out_json = Path("runtime/intel_today.json")
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(
        json.dumps({"date": args.date, "matches": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if hupu_rows_added or hupu_tomorrow_added:
        print(
            f"[today] merged hupu rows: +{hupu_rows_added} today, "
            f"+{hupu_tomorrow_added} tomorrow"
        )

    def intel_link(m: dict | None, title: str, date: str, slug: str = "", shell_id: str = "") -> str:
        for sid in (shell_id, slug):
            if sid:
                shell = site_dir / "intel" / f"match_{sid}.html"
                if shell.exists():
                    return f'<a class="b" href="{esc(shell.name)}">情报 →</a>'
        if not m:
            pass
        else:
            for rep in m.get("reports", []) or []:
                name = str(rep).rsplit("/", 1)[-1]
                if (site_dir / "intel" / name).exists():
                    return f'<a class="b" href="{esc(name)}">情报 →</a>'
        # 扫描站点目录：按对阵关键词匹配（服务器自动产出等均可命中）
        mm = re.search(r"(.+?)\s+vs\s+(.+?)\s*(?:\(|\-|$)", title or "", re.I)
        if not mm:
            return ""
        k1 = [w for w in re.split(r"\s+", re.sub(r"\(.*?\)", "", mm.group(1))) if len(w) > 2]
        k2 = [w for w in re.split(r"\s+", re.sub(r"\(.*?\)", "", mm.group(2))) if len(w) > 2]
        if not k1 or not k2:
            return ""
        matches = []
        for f in (site_dir / "intel").glob(f"intel_danmu_*{date}*.html"):
            low = f.name.lower()
            if any(w.lower() in low for w in k1) and any(w.lower() in low for w in k2):
                matches.append(f.name)
        if not matches:
            return ""
        # 优先时间轴壳（match_*.html，支持节点切换）
        for f in (site_dir / "intel").glob(f"match_*{date}*.html"):
            low = f.name.lower()
            if any(w.lower() in low for w in k1) and any(w.lower() in low for w in k2):
                return f'<a class="b" href="{esc(f.name)}">情报 →</a>'
        # 优先整场页（非 _live），否则局中页
        matches.sort(key=lambda n: ("_live" in n, n))
        name = matches[0]
        return f'<a class="b" href="{esc(name)}">情报 →</a>'

    leagues = sorted({r["league"] for r in rows if r["league"] != "-"})
    chips = '<button class="chip" aria-pressed="true" data-lg="all">全部</button>' + "".join(
        f'<button class="chip" aria-pressed="false" data-lg="{esc(l)}">{esc(l)}</button>' for l in leagues
    )

    grouped = {"upcoming": [], "live": [], "ended": []}
    for r in rows:
        grouped[status_of(r)].append(r)
    def start_ts(r: dict) -> float:
        dt = parse_dt(r.get("start_raw"))
        return dt.timestamp() if dt else float("inf")

    grouped["upcoming"].sort(key=start_ts)
    grouped["live"].sort(key=start_ts)
    grouped["ended"].sort(key=lambda r: r.get("date", ""), reverse=True)

    def row_html(r: dict) -> str:
        _, m = match_info(r["title"], r.get("date", ""))
        result = r.get("_hupu_result", "") or (
            (m or {}).get("result_inferred", "") if m else ""
        )
        cls = status_of(r)
        # 开赛时间以 matches.json 官方登记为准（教训 2026-08-27：
        # watchlist 快照 22:00 vs Liquipedia 官方 22:30，页面曾显示错误时间）
        show_time = r.get("time", "") or r.get("date", "")
        if m and m.get("start_time"):
            show_time = fmt_time(m["start_time"]) or show_time
        badge = {
            "upcoming": '<span class="bd up">未开始</span>',
            "live": '<span class="bd live">进行中</span>',
            "ended": '<span class="bd end">已结束</span>',
        }[cls]
        link = intel_link(
            m, r["title"], r.get("date", ""), r.get("slug", ""), r.get("_hupu_shell", "")
        )
        st = f'<span class="st">{badge}'
        if cls == "ended" and result:
            st += f'<span class="rs" title="{esc(result)}">{esc(result[:34])}</span>'
        elif cls == "ended":
            if r.get("_hupu_status"):
                st += '<span class="rs">虎扑比分待核对</span>'
            else:
                st += '<span class="rs">结果待回填</span>'
        st += market_link(r.get("slug", ""), r)  # 市场链接（带联盟后缀）
        prematch = prematch_for(
            r["title"],
            r.get("date", ""),
            prematch_index,
            prematch_fixtures,
        )
        if prematch:
            st += (
                f'<a class="b" href="{esc(prematch.get("_prematch_href"))}">'
                '赛前情报 →</a>'
            )
        if link:
            st += link
        st += "</span>"
        return (
            f'<div class="row {cls}" data-league="{esc(r["league"])}">'
            f'<span class="lg">{esc(r["league"])}</span>'
            f'<span class="tm">{esc(short_title(r["title"]))}</span>'
            f'<span class="dt">{esc(show_time)}</span>{st}</div>'
        )

    def group_html(key: str, label: str, items: list) -> str:
        if not items:
            return ""
        inner = "".join(row_html(r) for r in items)
        return f'<div class="grp" id="{key}"><h3>{label}</h3>{inner}</div>'

    sched = (
        f'<div class="chips">{chips}</div>'
        + group_html("upcoming", "未开始（重点关注）", grouped["upcoming"])
        + group_html("live", "进行中", grouped["live"])
        + group_html("ended", "已结束", grouped["ended"])
    )
    if not rows:
        sched = '<div class="row"><span class="tm">今日无已确认 Polymarket 电竞场次（空结果必须过自检，勿当无比赛）</span></div>'

    # 今日情报区：今天已产出情报的比赛（有情报页）
    detail_rows = ""
    start_dates = actual_start_dates(Path("data/matches_today.json"))
    recent_dates = recent_intel_dates(args.date)
    today_md = [
        m for m in md_list
        if start_dates.get(str(m.get("id") or ""), str(m.get("date") or ""))
        in recent_dates
    ]
    for m in today_md:
        teams = m.get("teams", [])
        if len(teams) != 2:
            continue
        link = ""
        # 优先时间轴壳（2026-08-27：用户找不到局中入口——今日情报区曾直连
        # 赛前页，改为先进时间轴，可切换 BP/局中/局末节点）
        slug = m.get("event_slug") or m.get("slug") or ""
        if slug:
            shell = site_dir / "intel" / f"match_{slug}.html"
            if shell.exists():
                link = f'<a class="b" href="{esc(shell.name)}">情报 →</a>'
        for rep in m.get("reports", []) or []:
            name = str(rep).rsplit("/", 1)[-1]
            if (site_dir / "intel" / name).exists():
                link = link or f'<a class="b" href="{esc(name)}">情报页 →</a>'
                break
        if not link:
            continue
        result = m.get("result_inferred", "")
        detail_rows += (
            f'<div class="row"><span class="lg">{esc(m.get("league", "-"))}</span>'
            f'<span class="tm">{esc(" vs ".join(teams))}</span>'
            f'<span class="st">{link}</span></div>'
        )
    empty_detail = '<div class="row"><span class="tm">今日暂无已产出情报（比赛结束后自动生成）</span></div>'
    detail = (
        '<div class="card"><h2>今日情报</h2>'
        '<div class="sub">今日已产出情报的比赛（情报页完整复盘 / 局中快照）</div>'
        + (detail_rows or empty_detail) + '</div>'
    )

    prematch_today = [
        r for r in prematch_fixtures
        if str(r.get("date_bj") or "") == args.date
    ]
    prematch_today.sort(key=lambda r: (r.get("start_ts") or 0, r.get("sport") or ""))
    prematch_rows = ""
    for r in prematch_today:
        teams = resolve_schedule_teams(r, rows, args.date) or (r.get("teams") or [])
        if len(teams) != 2:
            continue
        winner = (r.get("winner_market") or {}).get("outcomes") or []
        top = max(
            winner,
            key=lambda x: float(x.get("fair_probability") or 0),
            default=None,
        )
        market = (
            f'{esc(top.get("name"))} {float(top.get("fair_probability")) * 100:.1f}%'
            if top else esc(r.get("market_state_label") or "市场缺口")
        )
        detail_href = r.get("detail_url") or "intel_prematch.html"
        prematch_rows += (
            '<div class="row" data-league="prematch">'
            f'<span class="lg">{esc(r.get("sport_short"))}</span>'
            f'<span class="tm">{esc(teams[0])} vs {esc(teams[1])}</span>'
            f'<span class="dt">{esc(str(r.get("start_at_bj") or ""))}</span>'
            '<span class="st"><span class="bd up">赛前</span>'
            f'<span class="rs">{esc(market)}</span>'
            f'<a class="b" href="{esc(detail_href)}">完整数据 →</a></span></div>'
        )
    prematch_body = prematch_rows or (
        '<div class="row"><span class="tm">今日暂无可关联的赛前数据</span></div>'
    )
    prematch_card = (
        '<div class="card"><h2>今日赛前情报</h2>'
        '<div class="sub">队伍、选手、地图/英雄池、赛事与市场共识'
        ' · <a class="b" href="intel_prematch.html">查看完整窗口 →</a></div>'
        f'<div class="grp">{prematch_body}</div>'
        '</div>'
    )

    tomorrow_rows = "".join(row_html(r) for r in rows_tomorrow)
    tomorrow_body = tomorrow_rows or (
        '<div class="row"><span class="tm">明日暂无已确认场次</span></div>'
    )
    tomorrow_html = (
        '<div class="card"><h2>明日预告</h2>'
        f'<div class="grp">{tomorrow_body}</div>'
        '<div class="note">明日重点比赛提前预告（以开赛当天自动页为准）</div></div>'
    )
    body = f'<div class="card"><h2>赛程</h2>{sched}<div class="note">未开始 = 重点关注；进行中 = 可看实时情报；已结束 = 置灰 + 结果说明。关注联赛：LPL / LCK / LEC（英雄联盟）。</div></div>{prematch_card}{tomorrow_html}{detail}'

    page = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="今日比赛 · Polymarket 电竞白名单场次 · 弹幕情报库">
<link rel="icon" type="image/svg+xml" href="../favicon.svg">
<title>今日比赛 · {args.date} · 弹幕情报库</title><style>
:root{{--bg:#f5f5f7;--card:#fff;--ink:#1d1d1f;--sub:#6e6e73;--line:#e5e5ea;--accent:#0071e3}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC","Microsoft YaHei",sans-serif;line-height:1.6;padding:26px 16px 60px}}
.wrap{{max-width:860px;margin:0 auto}}
nav{{position:sticky;top:0;z-index:10;background:rgba(245,245,247,.86);backdrop-filter:saturate(180%) blur(16px);border-bottom:1px solid var(--line);margin-bottom:22px}}
nav .inner{{display:flex;align-items:center;gap:16px;max-width:860px;margin:0 auto;padding:11px 16px;flex-wrap:wrap}}
nav a{{color:var(--sub);text-decoration:none;font-size:13px;font-weight:500}}
nav a:hover{{color:var(--accent)}}
nav .crumb{{color:var(--sub);font-size:12px}}
h1{{font-size:22px;font-weight:700;margin-bottom:4px}}
.sub{{color:var(--sub);font-size:13px;margin-bottom:16px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px 20px}}
.card h2{{font-size:16px;font-weight:800;margin-bottom:2px}}
.grp{{margin-top:10px}}
.grp h3{{font-size:12.5px;font-weight:700;color:var(--sub);margin:10px 0 2px}}
.row{{display:flex;justify-content:space-between;gap:12px;align-items:center;padding:10px 2px;border-bottom:1px solid var(--line);font-size:13.5px}}
.row:last-child{{border-bottom:0}}
.row.ended{{opacity:.62}}
.row.ended .tm{{text-decoration:line-through}}
.chips{{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}}
.chip{{border:1px solid var(--line);background:var(--card);border-radius:999px;padding:5px 13px;font-size:12px;font-weight:600;color:var(--sub);cursor:pointer}}
.chip[aria-pressed="true"]{{background:var(--accent);border-color:var(--accent);color:#fff}}
.lg{{font-size:11px;font-weight:700;color:var(--accent);background:#e8f1fd;border-radius:999px;padding:2px 9px;flex:none}}
.tm{{font-weight:600}}
.dt{{color:var(--sub);font-size:12px;flex:none}}
.st{{display:flex;gap:8px;align-items:center;flex:none}}
.bd{{font-size:10.5px;font-weight:700;border-radius:999px;padding:2px 9px}}
.bd.up{{color:var(--accent);background:#e8f1fd}}
.bd.live{{color:#b45309;background:#fef3e2}}
.bd.end{{color:var(--sub);background:#f0f0f2}}
.rs{{color:var(--sub);font-size:11.5px;max-width:220px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.st .b{{color:var(--accent);text-decoration:none;font-size:12px;font-weight:600}}
.note{{color:var(--sub);font-size:12px;margin-top:10px}}
.st a{{color:var(--accent);text-decoration:none}}
footer{{margin-top:16px;font-size:11.5px;color:var(--sub);border-top:1px solid var(--line);padding-top:12px}}
@media(max-width:640px){{.row{{flex-wrap:wrap}} .dt{{order:3;width:100%}}}}
</style></head><body><div class="wrap">
<h1>今日比赛</h1>
<div class="sub">电竞热门比赛 · {args.date} · 数据源：Polymarket 实时扫描 + 情报库 slug + 虎扑赛程（CS2/LOL 补漏）</div>
{body}
<footer>弹幕情报库 · 每日自动更新</footer>
<script>
(function () {{
  var chips = document.querySelectorAll(".chip");
  var rows = document.querySelectorAll(".row[data-league]");
  chips.forEach(function (c) {{
    c.addEventListener("click", function () {{
      chips.forEach(function (x) {{ x.setAttribute("aria-pressed", x === c ? "true" : "false"); }});
  var lg = c.getAttribute("data-lg");
  rows.forEach(function (r) {{
    var ok = (lg === "all" || r.getAttribute("data-league") === lg);
    r.style.display = ok ? "" : "none";
    var grp = r.closest(".grp");
    if (grp) {{
      var any = Array.prototype.some.call(grp.querySelectorAll(".row"), function (x) {{ return x.style.display !== "none"; }});
      grp.style.display = any ? "" : "none";
    }}
  }});
    }});
  }});
}})();
</script>
</div></body></html>"""

    site_dir = Path(args.site_dir)
    (site_dir / "intel").mkdir(parents=True, exist_ok=True)
    (site_dir / "intel" / "today.html").write_text(page, encoding="utf-8")
    print(f"wrote runtime/intel_today.json + {site_dir}/intel/today.html ({len(rows)} matches)")


if __name__ == "__main__":
    main()
