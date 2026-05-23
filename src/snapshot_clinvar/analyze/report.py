from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd

from .survival import KMResult

_W = 62  # 출력 너비


def _median_str(km: KMResult) -> str:
    if km.n_total == 0:
        return "데이터 없음"
    if km.median_years is None:
        best = max(km.at_1yr, km.at_2yr, km.at_3yr, km.at_5yr)
        pct = f"{best:.0%}"
        t = "5yr" if best == km.at_5yr else ("3yr" if best == km.at_3yr else "2yr")
        return f"관찰 기간 내 미도달 ({t} 시점 {pct} resolve)"
    return f"{km.median_years:.1f}년"


def _pct(v: float) -> str:
    return f"{v:.0%}"


def format_table(
    overall: KMResult,
    by_direction: dict[str, KMResult],
    gene_df: pd.DataFrame,
    cohort_since: str = "2019",
) -> str:
    lines: list[str] = []
    sep = "━" * _W

    lines += [
        sep,
        f" VUS 재평가 권고 주기 분석  (코호트: {cohort_since}-01 ~)",
        sep,
        "",
        " 전체 VUS 코호트",
        f"   대상 변이 수    : {overall.n_total:,}",
        f"   Resolve된 변이  : {overall.n_resolved:,} ({overall.resolve_rate:.1%})",
        f"   권고 재평가 주기 : {_median_str(overall)}",
        "",
        " 방향별 분석",
    ]

    for direction, label in (("pathogenic", "→ P/LP"), ("benign", "→ B/LB")):
        km = by_direction.get(direction)
        if km and km.n_total:
            lines.append(
                f"   {label:<8} : 중앙값 {_median_str(km):<20}"
                f"  (1yr {_pct(km.at_1yr)}  3yr {_pct(km.at_3yr)}  5yr {_pct(km.at_5yr)})"
            )

    if not gene_df.empty:
        top = gene_df.head(20)
        lines += [
            "",
            f" 유전자별 상위 {len(top)}개  (resolve율 기준)",
            f" {'유전자':<10} {'대상':>6} {'Resolved':>8} {'resolve율':>9}  {'중앙값':>6}  {'1yr':>5}  {'3yr':>5}  {'5yr':>5}",
            " " + "─" * (_W - 1),
        ]
        for _, row in top.iterrows():
            med_val = row["median_years"]
            med = f"{med_val:.1f}yr" if (med_val is not None and med_val == med_val) else ">obs"
            lines.append(
                f" {row['gene_symbol']:<10} {row['n_total']:>6,} {row['n_resolved']:>8,}"
                f" {row['resolve_rate']:>9.1%}  {med:>6}  {row['at_1yr']:>5.1%}"
                f"  {row['at_3yr']:>5.1%}  {row['at_5yr']:>5.1%}"
            )

    lines.append(sep)
    return "\n".join(lines)


def format_json(
    overall: KMResult,
    by_direction: dict[str, KMResult],
    gene_df: pd.DataFrame,
    cohort_since: str = "2019",
) -> str:
    def _km_dict(km: KMResult) -> dict:
        return {
            "n_total": km.n_total,
            "n_resolved": km.n_resolved,
            "resolve_rate": round(km.resolve_rate, 4),
            "median_years": km.median_years,
            "at_1yr": km.at_1yr,
            "at_2yr": km.at_2yr,
            "at_3yr": km.at_3yr,
            "at_5yr": km.at_5yr,
        }

    payload = {
        "cohort_since": f"{cohort_since}-01",
        "generated_at": date.today().isoformat(),
        "overall": _km_dict(overall),
        "by_direction": {k: _km_dict(v) for k, v in by_direction.items()},
        "by_gene": (
            gene_df.where(gene_df.notna(), other=None).to_dict(orient="records")
            if not gene_df.empty else []
        ),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def write_csv(gene_df: pd.DataFrame, path: Path) -> None:
    gene_df.to_csv(path, index=False)
