from __future__ import annotations

import pathlib
import sqlite3

import pytest

from snapshot_clinvar.db.schema import init_db
from snapshot_clinvar.db.ingest import ingest_snapshot, register_snapshot
from snapshot_clinvar.db.query import (
    get_variant,
    get_vcv_history,
    get_scv_history,
    get_scv_history_by_accession,
    list_snapshots,
    search_variants,
)
from snapshot_clinvar.parse.base import ParsedSubmission, ParsedVariant


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def conn(tmp_path: pathlib.Path) -> sqlite3.Connection:
    return init_db(tmp_path / "test.db")


def _v(
    vid: int = 1,
    gene: str = "BRCA1",
    vcv: str | None = None,
    hgvs: str | None = "NM_007294.4:c.1A>G",
    agg_cls: str = "Pathogenic",
    agg_rs: str = "criteria provided, single submitter",
    submissions: list[ParsedSubmission] | None = None,
) -> ParsedVariant:
    return ParsedVariant(
        variation_id=vid,
        vcv_accession=vcv or f"VCV{vid:09d}",
        gene_symbol=gene,
        hgvs=hgvs,
        chrom_grch38="17",
        pos_grch38=43094692,
        ref="G",
        alt="A",
        aggregate_classification=agg_cls,
        aggregate_review_status=agg_rs,
        submitter_count=len(submissions) if submissions else 0,
        submissions=submissions or [],
    )


def _s(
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


def _load(conn, date: str, tmp_path, variants):
    p = tmp_path / f"{date}.xml.gz"
    sid = register_snapshot(conn, date, p)
    ingest_snapshot(conn, iter(variants), sid)
    return sid


# ---------------------------------------------------------------------------
# get_variant
# ---------------------------------------------------------------------------

def test_get_variant_returns_latest(conn, tmp_path):
    _load(conn, "2024-01", tmp_path, [_v(agg_cls="Pathogenic")])
    _load(conn, "2025-01", tmp_path, [_v(agg_cls="Benign")])

    row = get_variant(conn, 1)
    assert row is not None
    assert row.aggregate_classification == "Benign"
    assert row.variation_id == 1
    assert row.gene_symbol == "BRCA1"


def test_get_variant_not_found_returns_none(conn):
    assert get_variant(conn, 9999) is None


# ---------------------------------------------------------------------------
# search_variants
# ---------------------------------------------------------------------------

def test_search_by_gene(conn, tmp_path):
    _load(conn, "2024-01", tmp_path, [
        _v(vid=1, gene="BRCA1"),
        _v(vid=2, gene="BRCA2"),
        _v(vid=3, gene="BRCA1"),
    ])
    results = search_variants(conn, gene_symbol="BRCA1")
    assert len(results) == 2
    assert all(r.gene_symbol == "BRCA1" for r in results)


def test_search_gene_case_insensitive(conn, tmp_path):
    _load(conn, "2024-01", tmp_path, [_v(vid=1, gene="BRCA1")])
    assert len(search_variants(conn, gene_symbol="brca1")) == 1


def test_search_by_vcv_accession(conn, tmp_path):
    _load(conn, "2024-01", tmp_path, [_v(vid=1, vcv="VCV000000001"), _v(vid=2, vcv="VCV000000002")])
    results = search_variants(conn, vcv_accession="VCV000000001")
    assert len(results) == 1 and results[0].vcv_accession == "VCV000000001"


def test_search_by_hgvs_substr(conn, tmp_path):
    _load(conn, "2024-01", tmp_path, [
        _v(vid=1, hgvs="NM_007294.4:c.1A>G"),
        _v(vid=2, hgvs="NM_007294.4:c.100T>C"),
        _v(vid=3, hgvs="NM_000059.4:c.5A>T"),
    ])
    results = search_variants(conn, hgvs_substr="NM_007294")
    assert len(results) == 2


def test_search_no_condition_returns_all(conn, tmp_path):
    _load(conn, "2024-01", tmp_path, [_v(vid=i) for i in range(1, 6)])
    assert len(search_variants(conn)) == 5


def test_search_limit(conn, tmp_path):
    _load(conn, "2024-01", tmp_path, [_v(vid=i) for i in range(1, 11)])
    assert len(search_variants(conn, limit=3)) == 3


def test_search_combined_conditions(conn, tmp_path):
    _load(conn, "2024-01", tmp_path, [
        _v(vid=1, gene="BRCA1", hgvs="NM_007294.4:c.1A>G"),
        _v(vid=2, gene="BRCA1", hgvs="NM_007294.4:c.100T>C"),
        _v(vid=3, gene="BRCA2", hgvs="NM_007294.4:c.1A>G"),
    ])
    results = search_variants(conn, gene_symbol="BRCA1", hgvs_substr="c.1A>G")
    assert len(results) == 1 and results[0].variation_id == 1


# ---------------------------------------------------------------------------
# get_vcv_history
# ---------------------------------------------------------------------------

def test_vcv_history_chronological(conn, tmp_path):
    _load(conn, "2023-01", tmp_path, [_v(agg_cls="Pathogenic")])
    _load(conn, "2024-01", tmp_path, [_v(agg_cls="Uncertain significance")])
    _load(conn, "2025-01", tmp_path, [_v(agg_cls="Benign")])

    hist = get_vcv_history(conn, 1)
    assert len(hist) == 3
    assert [h.aggregate_classification for h in hist] == [
        "Pathogenic", "Uncertain significance", "Benign"
    ]
    assert hist[0].snapshot_date == "2023-01"


def test_vcv_history_no_change_not_repeated(conn, tmp_path):
    _load(conn, "2023-01", tmp_path, [_v(agg_cls="Pathogenic")])
    _load(conn, "2024-01", tmp_path, [_v(agg_cls="Pathogenic")])  # 변화 없음

    hist = get_vcv_history(conn, 1)
    assert len(hist) == 1


def test_vcv_history_empty_for_unknown(conn):
    assert get_vcv_history(conn, 9999) == []


def test_vcv_history_review_status_change(conn, tmp_path):
    _load(conn, "2023-01", tmp_path, [_v(agg_rs="no assertion criteria provided")])
    _load(conn, "2024-01", tmp_path, [_v(agg_rs="criteria provided, single submitter")])

    hist = get_vcv_history(conn, 1)
    assert len(hist) == 2
    assert hist[1].aggregate_review_status == "criteria provided, single submitter"


# ---------------------------------------------------------------------------
# get_scv_history
# ---------------------------------------------------------------------------

def test_scv_history_by_variation(conn, tmp_path):
    _load(conn, "2023-01", tmp_path, [_v(submissions=[_s(cls="Pathogenic")])])
    _load(conn, "2024-01", tmp_path, [_v(submissions=[_s(cls="Benign")])])

    hist = get_scv_history(conn, 1)
    assert len(hist) == 2
    assert hist[0].classification == "Pathogenic"
    assert hist[1].classification == "Benign"
    assert hist[0].submitter_name == "LabA"


def test_scv_history_multiple_scvs(conn, tmp_path):
    subs = [_s(scv="SCV000000001", cls="Pathogenic"), _s(scv="SCV000000002", cls="Benign")]
    _load(conn, "2023-01", tmp_path, [_v(submissions=subs)])

    hist = get_scv_history(conn, 1)
    assert len(hist) == 2
    scvs = {h.scv_accession for h in hist}
    assert scvs == {"SCV000000001", "SCV000000002"}


def test_scv_history_empty_for_unknown(conn):
    assert get_scv_history(conn, 9999) == []


# ---------------------------------------------------------------------------
# get_scv_history_by_accession
# ---------------------------------------------------------------------------

def test_scv_history_by_accession(conn, tmp_path):
    _load(conn, "2023-01", tmp_path, [_v(submissions=[_s(cls="Pathogenic")])])
    _load(conn, "2024-01", tmp_path, [_v(submissions=[_s(cls="Uncertain significance")])])

    hist = get_scv_history_by_accession(conn, "SCV000000001")
    assert len(hist) == 2
    assert hist[0].classification == "Pathogenic"
    assert hist[1].classification == "Uncertain significance"


def test_scv_history_by_accession_not_found(conn):
    assert get_scv_history_by_accession(conn, "SCV999999999") == []


# ---------------------------------------------------------------------------
# list_snapshots
# ---------------------------------------------------------------------------

def test_list_snapshots_ordered(conn, tmp_path):
    _load(conn, "2025-01", tmp_path, [])
    _load(conn, "2023-01", tmp_path, [])
    _load(conn, "2024-01", tmp_path, [])

    snaps = list_snapshots(conn)
    dates = [s["snapshot_date"] for s in snaps]
    assert dates == ["2023-01", "2024-01", "2025-01"]


def test_list_snapshots_empty(conn):
    assert list_snapshots(conn) == []
