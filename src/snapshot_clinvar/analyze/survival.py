from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd
from lifelines import KaplanMeierFitter


@dataclass
class KMResult:
    n_total: int
    n_resolved: int
    median_years: float | None          # None = 관찰 기간 내 50% 미도달
    ci_lower: float | None
    ci_upper: float | None
    at_1yr: float
    at_2yr: float
    at_3yr: float
    at_5yr: float
    kmf: KaplanMeierFitter = field(repr=False)

    @property
    def resolve_rate(self) -> float:
        return self.n_resolved / self.n_total if self.n_total else 0.0


def _fit(df: pd.DataFrame, label: str = "VUS") -> KMResult:
    if df.empty:
        kmf = KaplanMeierFitter()
        return KMResult(0, 0, None, None, None, 0.0, 0.0, 0.0, 0.0, kmf)

    kmf = KaplanMeierFitter()
    kmf.fit(df["duration_years"], event_observed=df["event"], label=label)

    median = kmf.median_survival_time_
    median_val: float | None = None if median != median or median == float("inf") else float(median)

    ci_lower: float | None = None
    ci_upper: float | None = None
    if median_val is not None:
        try:
            ci_df = kmf.confidence_interval_
            ci_lower = float(ci_df.iloc[-1, 0])
            ci_upper = float(ci_df.iloc[-1, 1])
        except Exception:
            pass

    def _at(t: float) -> float:
        sf = kmf.survival_function_at_times([t]).values[0]
        return round(1.0 - float(sf), 4)

    return KMResult(
        n_total=len(df),
        n_resolved=int(df["event"].sum()),
        median_years=median_val,
        ci_lower=ci_lower,
        ci_upper=ci_upper,
        at_1yr=_at(1.0),
        at_2yr=_at(2.0),
        at_3yr=_at(3.0),
        at_5yr=_at(5.0),
        kmf=kmf,
    )


def compute_overall(cohort_df: pd.DataFrame) -> KMResult:
    """전체 VUS 코호트 KM."""
    return _fit(cohort_df, label="All VUS")


def compute_by_direction(cohort_df: pd.DataFrame) -> dict[str, KMResult]:
    """방향별 KM: pathogenic / benign.

    각 서브코호트는 해당 방향으로 resolve된 변이 + 아직 resolve 안 된 변이를 포함.
    다른 방향으로 resolve된 변이는 그 시점에 censored 처리.
    """
    results: dict[str, KMResult] = {}
    for direction in ("pathogenic", "benign"):
        sub = cohort_df.copy()
        # 반대 방향으로 resolve된 경우 → censored (event=False, duration 그대로)
        opposite = sub["resolve_direction"].notna() & (sub["resolve_direction"] != direction)
        sub.loc[opposite, "event"] = False
        results[direction] = _fit(sub, label=f"VUS → {direction}")
    return results


def compute_gene_breakdown(
    cohort_df: pd.DataFrame,
    min_variants: int = 10,
) -> pd.DataFrame:
    """유전자별 KM 통계 DataFrame.

    컬럼: gene_symbol, n_total, n_resolved, resolve_rate,
          median_years, at_1yr, at_2yr, at_3yr, at_5yr
    """
    rows = []
    for gene, grp in cohort_df.groupby("gene_symbol"):
        if len(grp) < min_variants:
            continue
        res = _fit(grp, label=str(gene))
        rows.append({
            "gene_symbol": gene,
            "n_total": res.n_total,
            "n_resolved": res.n_resolved,
            "resolve_rate": round(res.resolve_rate, 4),
            "median_years": res.median_years,
            "at_1yr": res.at_1yr,
            "at_2yr": res.at_2yr,
            "at_3yr": res.at_3yr,
            "at_5yr": res.at_5yr,
        })

    if not rows:
        return pd.DataFrame(columns=[
            "gene_symbol", "n_total", "n_resolved", "resolve_rate",
            "median_years", "at_1yr", "at_2yr", "at_3yr", "at_5yr",
        ])

    return (
        pd.DataFrame(rows)
        .sort_values("resolve_rate", ascending=False)
        .reset_index(drop=True)
    )
