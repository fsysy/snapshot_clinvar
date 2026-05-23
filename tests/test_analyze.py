"""analyze 모듈 테스트 — cohort 추출, KM 계산, 포맷 단위 테스트."""
from __future__ import annotations

import json
import sqlite3

import pandas as pd
import pytest

from snapshot_clinvar.analyze.cohort import (
    VUS_LABELS, PATHOGENIC_LABELS, BENIGN_LABELS,
    build_vus_cohort, _ym_to_months, _months_to_years,
)
from snapshot_clinvar.analyze.survival import (
    KMResult, compute_overall, compute_by_direction, compute_gene_breakdown,
)
from snapshot_clinvar.analyze.report import format_table, format_json, write_csv
from snapshot_clinvar.db.schema import init_db


# ---------------------------------------------------------------------------
# 픽스처
# ---------------------------------------------------------------------------

def _add_snapshot(conn, date: str, sid: int):
    conn.execute(
        "INSERT INTO snapshots (snapshot_id, snapshot_date, file_path) VALUES (?, ?, ?)",
        (sid, date, f"/fake/{date}.xml.gz"),
    )


def _add_variant(conn, vid: int, gene: str, vcv: str):
    conn.execute(
        """INSERT INTO variants
           (variation_id, vcv_accession, gene_symbol, aggregate_classification,
            aggregate_review_status, submitter_count)
           VALUES (?, ?, ?, '', '', 0)""",
        (vid, vcv, gene),
    )


def _add_vh(conn, vid: int, date: str, cls: str, sid: int):
    conn.execute(
        """INSERT INTO variation_history
           (variation_id, snapshot_id, aggregate_classification, aggregate_review_status)
           VALUES (?, ?, ?, '')""",
        (vid, sid, cls),
    )


@pytest.fixture
def db(tmp_path):
    """
    스냅샷: 2019-01(s1), 2021-01(s2), 2023-01(s3), 2026-01(s4)

    BRCA1 (vid 1~5):
      vid=1  VUS 2019-01 → P 2021-01  (resolve: pathogenic, 2yr)
      vid=2  VUS 2019-01 → P 2023-01  (resolve: pathogenic, 4yr)
      vid=3  VUS 2019-01 → B 2021-01  (resolve: benign, 2yr)
      vid=4  VUS 2019-01 → VUS 2026-01 (censored, 7yr)
      vid=5  VUS 2021-01 → VUS 2026-01 (censored, 5yr)

    TP53 (vid 6~8):
      vid=6  VUS 2019-01 → B 2023-01  (resolve: benign, 4yr)
      vid=7  VUS 2019-01 → VUS 2026-01 (censored, 7yr)
      vid=8  VUS 2019-01 → VUS 2026-01 (censored, 7yr)

    RARE (vid 9) — min_variants 필터 대상:
      vid=9  VUS 2019-01 → P 2021-01
    """
    db_path = tmp_path / "test.db"
    conn = init_db(db_path)

    _add_snapshot(conn, "2019-01", 1)
    _add_snapshot(conn, "2021-01", 2)
    _add_snapshot(conn, "2023-01", 3)
    _add_snapshot(conn, "2026-01", 4)

    for vid, gene, vcv in [
        (1, "BRCA1", "VCV000000001"),
        (2, "BRCA1", "VCV000000002"),
        (3, "BRCA1", "VCV000000003"),
        (4, "BRCA1", "VCV000000004"),
        (5, "BRCA1", "VCV000000005"),
        (6, "TP53",  "VCV000000006"),
        (7, "TP53",  "VCV000000007"),
        (8, "TP53",  "VCV000000008"),
        (9, "RARE",  "VCV000000009"),
    ]:
        _add_variant(conn, vid, gene, vcv)

    P = "Pathogenic"
    B = "Benign"
    V = "Uncertain significance"

    history = [
        # vid, date, cls, sid
        (1, "2019-01", V, 1), (1, "2021-01", P, 2),
        (2, "2019-01", V, 1), (2, "2023-01", P, 3),
        (3, "2019-01", V, 1), (3, "2021-01", B, 2),
        (4, "2019-01", V, 1), (4, "2026-01", V, 4),
        (5, "2021-01", V, 2), (5, "2026-01", V, 4),
        (6, "2019-01", V, 1), (6, "2023-01", B, 3),
        (7, "2019-01", V, 1), (7, "2026-01", V, 4),
        (8, "2019-01", V, 1), (8, "2026-01", V, 4),
        (9, "2019-01", V, 1), (9, "2021-01", P, 2),
    ]
    for vid, date, cls, sid in history:
        _add_vh(conn, vid, date, cls, sid)

    conn.commit()
    return conn


# ---------------------------------------------------------------------------
# cohort 유틸
# ---------------------------------------------------------------------------

def test_ym_to_months():
    assert _ym_to_months("2019-01") == 2019 * 12 + 1
    assert _ym_to_months("2021-06") == 2021 * 12 + 6


def test_months_to_years_minimum_one_month():
    assert _months_to_years(0) == pytest.approx(1 / 12)
    assert _months_to_years(12) == pytest.approx(1.0)
    assert _months_to_years(24) == pytest.approx(2.0)


# ---------------------------------------------------------------------------
# build_vus_cohort
# ---------------------------------------------------------------------------

def test_cohort_size(db):
    df = build_vus_cohort(db, since_year="2019")
    assert len(df) == 9


def test_cohort_excludes_pre_since(db):
    # 2021 이후만 → vid=5 (2021-01 첫 VUS)는 포함, vid=1~4,6~9 (2019-01 첫 VUS)는 제외
    df = build_vus_cohort(db, since_year="2021")
    assert len(df) == 1
    assert df.iloc[0]["variation_id"] == 5


def test_resolve_direction_pathogenic(db):
    df = build_vus_cohort(db, since_year="2019")
    row = df[df["variation_id"] == 1].iloc[0]
    assert row["event"] == True  # noqa: E712  (numpy bool)
    assert row["resolve_direction"] == "pathogenic"
    assert row["duration_years"] == pytest.approx(2.0)


def test_resolve_direction_benign(db):
    df = build_vus_cohort(db, since_year="2019")
    row = df[df["variation_id"] == 3].iloc[0]
    assert row["event"] == True  # noqa: E712
    assert row["resolve_direction"] == "benign"
    assert row["duration_years"] == pytest.approx(2.0)


def test_censored_observation(db):
    df = build_vus_cohort(db, since_year="2019")
    row = df[df["variation_id"] == 4].iloc[0]
    assert row["event"] == False  # noqa: E712
    assert row["resolve_direction"] is None
    # 2019-01 ~ 2026-01 = 84개월 = 7년
    assert row["duration_years"] == pytest.approx(7.0)


def test_cohort_columns(db):
    df = build_vus_cohort(db, since_year="2019")
    expected = {"variation_id", "gene_symbol", "t0_date", "resolve_date",
                "resolve_direction", "duration_years", "event"}
    assert expected.issubset(set(df.columns))


def test_gene_symbol_populated(db):
    df = build_vus_cohort(db, since_year="2019")
    brca1_rows = df[df["gene_symbol"] == "BRCA1"]
    assert len(brca1_rows) == 5


# ---------------------------------------------------------------------------
# compute_overall
# ---------------------------------------------------------------------------

def test_overall_n_total(db):
    df = build_vus_cohort(db, since_year="2019")
    km = compute_overall(df)
    assert km.n_total == 9


def test_overall_n_resolved(db):
    df = build_vus_cohort(db, since_year="2019")
    km = compute_overall(df)
    # vid 1,2,3,6,9 → 5개 resolve
    assert km.n_resolved == 5


def test_overall_at_rates_increase(db):
    df = build_vus_cohort(db, since_year="2019")
    km = compute_overall(df)
    assert km.at_1yr <= km.at_2yr <= km.at_3yr <= km.at_5yr


def test_overall_empty_df():
    empty = pd.DataFrame(columns=["duration_years", "event"])
    km = compute_overall(empty)
    assert km.n_total == 0
    assert km.median_years is None


# ---------------------------------------------------------------------------
# compute_by_direction
# ---------------------------------------------------------------------------

def test_by_direction_keys(db):
    df = build_vus_cohort(db, since_year="2019")
    result = compute_by_direction(df)
    assert set(result.keys()) == {"pathogenic", "benign"}


def test_by_direction_pathogenic_resolved(db):
    df = build_vus_cohort(db, since_year="2019")
    result = compute_by_direction(df)
    # vid 1,2,9 → pathogenic resolve
    assert result["pathogenic"].n_resolved == 3


def test_by_direction_benign_resolved(db):
    df = build_vus_cohort(db, since_year="2019")
    result = compute_by_direction(df)
    # vid 3,6 → benign resolve
    assert result["benign"].n_resolved == 2


def test_by_direction_opposite_censored(db):
    # pathogenic 코호트에서 benign resolve(vid3,6)는 censored → n_total 같아야 함
    df = build_vus_cohort(db, since_year="2019")
    result = compute_by_direction(df)
    assert result["pathogenic"].n_total == 9


# ---------------------------------------------------------------------------
# compute_gene_breakdown
# ---------------------------------------------------------------------------

def test_gene_breakdown_min_variants(db):
    df = build_vus_cohort(db, since_year="2019")
    gene_df = compute_gene_breakdown(df, min_variants=5)
    # BRCA1(5), TP53(3→제외), RARE(1→제외)
    assert set(gene_df["gene_symbol"]) == {"BRCA1"}


def test_gene_breakdown_columns(db):
    df = build_vus_cohort(db, since_year="2019")
    gene_df = compute_gene_breakdown(df, min_variants=1)
    expected = {"gene_symbol", "n_total", "n_resolved", "resolve_rate",
                "median_years", "at_1yr", "at_2yr", "at_3yr", "at_5yr"}
    assert expected.issubset(set(gene_df.columns))


def test_gene_breakdown_sorted_by_resolve_rate(db):
    df = build_vus_cohort(db, since_year="2019")
    gene_df = compute_gene_breakdown(df, min_variants=1)
    rates = gene_df["resolve_rate"].tolist()
    assert rates == sorted(rates, reverse=True)


def test_gene_breakdown_empty_when_all_filtered(db):
    df = build_vus_cohort(db, since_year="2019")
    gene_df = compute_gene_breakdown(df, min_variants=100)
    assert gene_df.empty


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

def test_format_table_contains_header(db):
    df = build_vus_cohort(db, since_year="2019")
    overall = compute_overall(df)
    by_dir = compute_by_direction(df)
    gene_df = compute_gene_breakdown(df, min_variants=1)
    out = format_table(overall, by_dir, gene_df)
    assert "VUS 재평가 권고 주기" in out
    assert "BRCA1" in out


def test_format_json_valid(db):
    df = build_vus_cohort(db, since_year="2019")
    overall = compute_overall(df)
    by_dir = compute_by_direction(df)
    gene_df = compute_gene_breakdown(df, min_variants=1)
    raw = format_json(overall, by_dir, gene_df)
    data = json.loads(raw)
    assert data["overall"]["n_total"] == 9
    assert "by_gene" in data
    assert len(data["by_gene"]) == 3  # BRCA1, TP53, RARE


def test_write_csv(db, tmp_path):
    df = build_vus_cohort(db, since_year="2019")
    gene_df = compute_gene_breakdown(df, min_variants=1)
    out_path = tmp_path / "result.csv"
    write_csv(gene_df, out_path)
    assert out_path.exists()
    loaded = pd.read_csv(out_path)
    assert "gene_symbol" in loaded.columns
    assert len(loaded) == 3


def test_format_table_median_not_reached():
    """중앙값 미도달 시 대체 문자열 포함."""
    empty_df = pd.DataFrame({
        "duration_years": [1.0, 2.0],
        "event": [False, False],
        "gene_symbol": ["X", "X"],
        "resolve_direction": [None, None],
    })
    overall = compute_overall(empty_df)
    by_dir = compute_by_direction(empty_df)
    gene_df = compute_gene_breakdown(empty_df, min_variants=1)
    out = format_table(overall, by_dir, gene_df)
    assert "미도달" in out
