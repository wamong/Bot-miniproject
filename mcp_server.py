from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP


mcp = FastMCP("LoL-PatchBot MCP")


@mcp.tool()
def classify_notice_type(text: str) -> dict[str, Any]:
    """패치노트 또는 일반 공지/이벤트/기타를 판별하고 버전과 날짜를 추출한다."""
    normalized = text.strip()
    patch_terms = ("패치", "패치노트", "nerf", "buff", "챔피언", "아이템", "스탯", "rework")
    patch_score = sum(term.lower() in normalized.lower() for term in patch_terms)

    if patch_score >= 2:
        notice_type = "패치노트"
    elif any(term in normalized.lower() for term in ("패치", "buff", "nerf", "rework")):
        notice_type = "패치노트"
    else:
        notice_type = "일반 공지/이벤트/기타"

    version_matches = re.findall(
        r"(?:패치\s*)?(?:버전\s*)?[vV]?(?:시즌\s*)?(\d{1,2}[._]\d{1,3}(?:[._]\d+)?)",
        normalized,
    )
    date_matches = re.findall(r"20\d{2}[./-]\d{1,2}[./-]\d{1,2}|20\d{2}년\s*\d{1,2}월\s*\d{1,2}일", normalized)

    return {
        "notice_type": notice_type,
        "patch_version": version_matches[0] if version_matches else None,
        "date": date_matches[0] if date_matches else None,
    }


@mcp.tool()
def calc_stat_change(before_val: float, after_val: float, stat_name: str = "스탯") -> dict[str, Any]:
    """스탯의 변경량과 변화율을 계산하고 버프/너프/변경 없음 방향을 반환한다."""
    delta = after_val - before_val
    percent = (delta / before_val * 100.0) if before_val != 0 else None

    if delta > 0:
        direction = "increase"
        direction_ko = "버프"
        sign = "+"
    elif delta < 0:
        direction = "decrease"
        direction_ko = "너프"
        sign = ""
    else:
        direction = "unchanged"
        direction_ko = "변경 없음"
        sign = ""

    percent_text = f"{percent:+.2f}%" if percent is not None else "변화율 계산 불가 (변경 전 값이 0)"
    return {
        "stat_name": stat_name,
        "before": before_val,
        "after": after_val,
        "delta": delta,
        "delta_text": f"{sign}{delta:g}" if sign or delta == 0 else f"{delta:g}",
        "percent": percent,
        "percent_text": percent_text,
        "direction": direction,
        "direction_ko": direction_ko,
    }


@mcp.tool()
def get_champion_opgg_stats(champion_name: str) -> dict[str, Any]:
    """my_data 또는 my_data_example CSV에서 챔피언의 티어/승률/픽률을 조회한다."""
    query = champion_name.strip().lower().replace(" ", "")
    search_roots = [Path("my_data"), Path("my_data_example")]

    for folder in search_roots:
        if not folder.exists():
            continue
        for csv_path in sorted(folder.rglob("*.csv")):
            try:
                with csv_path.open("r", encoding="utf-8", newline="") as handle:
                    for row_number, row in enumerate(csv.DictReader(handle), start=2):
                        candidate = str(row.get("champion", "")).strip().lower().replace(" ", "")
                        if candidate == query:
                            return {
                                "found": True,
                                "champion": row.get("champion", champion_name),
                                "tier": row.get("tier", ""),
                                "win_rate": row.get("win_rate", ""),
                                "pick_rate": row.get("pick_rate", ""),
                                "ban_rate": row.get("ban_rate", ""),
                                "role": row.get("role", ""),
                                "sample_period": row.get("sample_period", ""),
                                "trend_hint": row.get("trend_hint", ""),
                                "source": csv_path.relative_to(folder).as_posix(),
                                "row": row_number,
                            }
            except (OSError, csv.Error):
                continue

    return {
        "found": False,
        "champion": champion_name,
        "message": "제공된 자료에서 확인되지 않습니다.",
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
