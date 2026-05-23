from __future__ import annotations

import sqlite3
from typing import Any

import pandas as pd

VUS_LABELS: frozenset[str] = frozenset({
    "Uncertain significance",
    "Conflicting classifications of pathogenicity",
    "Conflicting interpretations of pathogenicity",
    "conflicting data from submitters",
})

PATHOGENIC_LABELS: frozenset[str] = frozenset({
    "Pathogenic",
    "Likely pathogenic",
    "Pathogenic/Likely pathogenic",
    "Pathogenic, low penetrance",
    "Likely pathogenic, low penetrance",
    "Pathogenic, risk factor",
    "Pathogenic; other",
    "Pathogenic, other",
})

BENIGN_LABELS: frozenset[str] = frozenset({
    "Benign",
    "Likely benign",
    "Benign/Likely benign",
})


def _placeholders(labels: frozenset[str]) -> tuple[str, list[str]]:
    lst = sorted(labels)
    return ", ".join("?" * len(lst)), lst


def _ym_to_months(ym: str) -> int:
    """'YYYY-MM' → 정수 (년*12 + 월)"""
    y, m = ym.split("-")
    return int(y) * 12 + int(m)


def _months_to_years(months: int) -> float:
    return max(months, 1) / 12.0


def build_vus_cohort(conn: sqlite3.Connection, since_year: str = "2019") -> pd.DataFrame:
    """VUS 코호트를 추출해 생존분석용 DataFrame으로 반환한다.

    since_year 이후 처음 VUS로 등장한 변이만 포함 (left-truncation 제거).

    반환 컬럼:
        variation_id, gene_symbol, t0_date, resolve_date,
        resolve_direction, duration_years, event
    """
    since_ym = f"{since_year}-01"

    vus_ph, vus_vals = _placeholders(VUS_LABELS)
    plp_ph, plp_vals = _placeholders(PATHOGENIC_LABELS)
    blb_ph, blb_vals = _placeholders(BENIGN_LABELS)
    resolve_ph = plp_ph + ", " + blb_ph
    resolve_vals = plp_vals + blb_vals

    sql = f"""
    WITH first_vus_ever AS (
        SELECT vh.variation_id, MIN(s.snapshot_date) AS t0_date
        FROM variation_history vh
        JOIN snapshots s ON vh.snapshot_id = s.snapshot_id
        WHERE vh.aggregate_classification IN ({vus_ph})
        GROUP BY vh.variation_id
    ),
    first_vus AS (
        SELECT variation_id, t0_date
        FROM first_vus_ever
        WHERE t0_date >= ?
    ),
    first_resolve AS (
        SELECT vh.variation_id,
               MIN(s.snapshot_date) AS resolve_date,
               vh.aggregate_classification AS resolve_cls
        FROM variation_history vh
        JOIN snapshots s ON vh.snapshot_id = s.snapshot_id
        JOIN first_vus fv ON vh.variation_id = fv.variation_id
        WHERE s.snapshot_date > fv.t0_date
          AND vh.aggregate_classification IN ({resolve_ph})
        GROUP BY vh.variation_id
    )
    SELECT
        fv.variation_id,
        v.gene_symbol,
        fv.t0_date,
        fr.resolve_date,
        fr.resolve_cls
    FROM first_vus fv
    JOIN variants v ON fv.variation_id = v.variation_id
    LEFT JOIN first_resolve fr ON fv.variation_id = fr.variation_id
    """

    params: list[Any] = vus_vals + [since_ym] + resolve_vals
    rows = conn.execute(sql, params).fetchall()

    latest_ym: str = conn.execute(
        "SELECT MAX(snapshot_date) FROM snapshots"
    ).fetchone()[0] or since_ym

    records = []
    for variation_id, gene_symbol, t0_date, resolve_date, resolve_cls in rows:
        end_date = resolve_date if resolve_date else latest_ym
        duration_months = _ym_to_months(end_date) - _ym_to_months(t0_date)
        duration_years = _months_to_years(duration_months)

        if resolve_cls in PATHOGENIC_LABELS:
            direction: str | None = "pathogenic"
        elif resolve_cls in BENIGN_LABELS:
            direction = "benign"
        else:
            direction = None

        records.append({
            "variation_id": variation_id,
            "gene_symbol": gene_symbol or "",
            "t0_date": t0_date,
            "resolve_date": resolve_date,
            "resolve_direction": direction,
            "duration_years": duration_years,
            "event": resolve_date is not None,
        })

    return pd.DataFrame(records)
