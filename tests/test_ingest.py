from __future__ import annotations

import pathlib
import sqlite3

import pytest

from snapshot_clinvar.db.schema import init_db
from snapshot_clinvar.db.ingest import ingest_snapshot, register_snapshot
from snapshot_clinvar.parse.base import ParsedSubmission, ParsedVariant


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def conn(tmp_path: pathlib.Path) -> sqlite3.Connection:
    return init_db(tmp_path / "test.db")


def _variant(
    variation_id: int = 1,
    agg_cls: str = "Pathogenic",
    agg_rs: str = "criteria provided, single submitter",
    submissions: list[ParsedSubmission] | None = None,
) -> ParsedVariant:
    return ParsedVariant(
        variation_id=variation_id,
        vcv_accession=f"VCV{variation_id:09d}",
        gene_symbol="BRCA1",
        hgvs="NM_007294.4:c.1A>G",
        chrom_grch38="17",
        pos_grch38=43094692,
        ref="G",
        alt="A",
        aggregate_classification=agg_cls,
        aggregate_review_status=agg_rs,
        submitter_count=len(submissions) if submissions else 0,
        submissions=submissions or [],
    )


def _submission(
    scv: str = "SCV000000001",
    cls: str = "Pathogenic",
    rs: str = "criteria provided, single submitter",
    submitter_id: str = "101",
    submitter_name: str = "LabA",
) -> ParsedSubmission:
    return ParsedSubmission(
        scv_accession=scv,
        submitter_id=submitter_id,
        submitter_name=submitter_name,
        classification=cls,
        review_status=rs,
        date_last_evaluated="2023-01-01",
        condition="Breast cancer",
        origin="germline",
    )


# ---------------------------------------------------------------------------
# register_snapshot
# ---------------------------------------------------------------------------

def test_register_snapshot_returns_id(conn, tmp_path):
    sid = register_snapshot(conn, "2024-01", tmp_path / "f.xml.gz")
    assert isinstance(sid, int) and sid > 0


def test_register_snapshot_idempotent(conn, tmp_path):
    p = tmp_path / "f.xml.gz"
    sid1 = register_snapshot(conn, "2024-01", p)
    sid2 = register_snapshot(conn, "2024-01", p)
    assert sid1 == sid2


# ---------------------------------------------------------------------------
# 첫 번째 스냅샷 적재
# ---------------------------------------------------------------------------

def test_first_ingest_records_vcv_diff(conn, tmp_path):
    sid = register_snapshot(conn, "2024-01", tmp_path / "f.xml.gz")
    v = _variant()
    stats = ingest_snapshot(conn, iter([v]), sid)

    assert stats["variants_upserted"] == 1
    assert stats["vcv_diffs"] == 1       # 신규 = 항상 diff

    row = conn.execute("SELECT * FROM variants WHERE variation_id=1").fetchone()
    assert row["aggregate_classification"] == "Pathogenic"
    assert row["last_snapshot_id"] == sid


def test_first_ingest_records_scv_diff(conn, tmp_path):
    sid = register_snapshot(conn, "2024-01", tmp_path / "f.xml.gz")
    sub = _submission()
    stats = ingest_snapshot(conn, iter([_variant(submissions=[sub])]), sid)

    assert stats["scv_diffs"] == 1
    row = conn.execute("SELECT * FROM submission_history WHERE scv_accession='SCV000000001'").fetchone()
    assert row["classification"] == "Pathogenic"
    assert row["snapshot_id"] == sid


# ---------------------------------------------------------------------------
# 두 번째 스냅샷 — 변화 없음 → diff 기록 안 함
# ---------------------------------------------------------------------------

def test_no_change_no_diff(conn, tmp_path):
    sid1 = register_snapshot(conn, "2024-01", tmp_path / "a.xml.gz")
    sid2 = register_snapshot(conn, "2025-01", tmp_path / "b.xml.gz")
    sub = _submission()
    ingest_snapshot(conn, iter([_variant(submissions=[sub])]), sid1)
    stats = ingest_snapshot(conn, iter([_variant(submissions=[sub])]), sid2)

    assert stats["vcv_diffs"] == 0
    assert stats["scv_diffs"] == 0

    vcv_rows = conn.execute("SELECT * FROM variation_history WHERE variation_id=1").fetchall()
    assert len(vcv_rows) == 1   # 첫 스냅샷 1건만


# ---------------------------------------------------------------------------
# 두 번째 스냅샷 — VCV classification 변화 → diff 기록
# ---------------------------------------------------------------------------

def test_vcv_classification_change_recorded(conn, tmp_path):
    sid1 = register_snapshot(conn, "2024-01", tmp_path / "a.xml.gz")
    sid2 = register_snapshot(conn, "2025-01", tmp_path / "b.xml.gz")
    ingest_snapshot(conn, iter([_variant(agg_cls="Pathogenic")]), sid1)
    stats = ingest_snapshot(conn, iter([_variant(agg_cls="Uncertain significance")]), sid2)

    assert stats["vcv_diffs"] == 1
    rows = conn.execute(
        "SELECT aggregate_classification FROM variation_history WHERE variation_id=1 ORDER BY snapshot_id"
    ).fetchall()
    assert [r["aggregate_classification"] for r in rows] == ["Pathogenic", "Uncertain significance"]


def test_vcv_review_status_change_recorded(conn, tmp_path):
    sid1 = register_snapshot(conn, "2024-01", tmp_path / "a.xml.gz")
    sid2 = register_snapshot(conn, "2025-01", tmp_path / "b.xml.gz")
    ingest_snapshot(conn, iter([_variant(agg_rs="no assertion criteria provided")]), sid1)
    stats = ingest_snapshot(conn, iter([_variant(agg_rs="criteria provided, single submitter")]), sid2)

    assert stats["vcv_diffs"] == 1


# ---------------------------------------------------------------------------
# SCV classification 변화
# ---------------------------------------------------------------------------

def test_scv_classification_change_recorded(conn, tmp_path):
    sid1 = register_snapshot(conn, "2024-01", tmp_path / "a.xml.gz")
    sid2 = register_snapshot(conn, "2025-01", tmp_path / "b.xml.gz")
    ingest_snapshot(conn, iter([_variant(submissions=[_submission(cls="Pathogenic")])]), sid1)
    stats = ingest_snapshot(conn, iter([_variant(submissions=[_submission(cls="Benign")])]), sid2)

    assert stats["scv_diffs"] == 1
    rows = conn.execute(
        "SELECT classification FROM submission_history WHERE scv_accession='SCV000000001' ORDER BY snapshot_id"
    ).fetchall()
    assert [r["classification"] for r in rows] == ["Pathogenic", "Benign"]


# ---------------------------------------------------------------------------
# submitters 테이블 upsert
# ---------------------------------------------------------------------------

def test_submitter_upserted(conn, tmp_path):
    sid = register_snapshot(conn, "2024-01", tmp_path / "f.xml.gz")
    sub = _submission(submitter_id="42", submitter_name="GeneticLab")
    ingest_snapshot(conn, iter([_variant(submissions=[sub])]), sid)

    row = conn.execute("SELECT submitter_name FROM submitters WHERE submitter_id='42'").fetchone()
    assert row["submitter_name"] == "GeneticLab"


# ---------------------------------------------------------------------------
# 복수 변이 동시 적재
# ---------------------------------------------------------------------------

def test_multiple_variants(conn, tmp_path):
    sid = register_snapshot(conn, "2024-01", tmp_path / "f.xml.gz")
    variants = [_variant(variation_id=i) for i in range(1, 6)]
    stats = ingest_snapshot(conn, iter(variants), sid)

    assert stats["variants_upserted"] == 5
    assert stats["vcv_diffs"] == 5
    count = conn.execute("SELECT COUNT(*) FROM variants").fetchone()[0]
    assert count == 5
