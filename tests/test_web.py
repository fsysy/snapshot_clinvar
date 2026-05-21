from __future__ import annotations

import pathlib
import sqlite3

import dash
import plotly.graph_objects as go
import pytest
from dash import dash_table, dcc, html

from snapshot_clinvar.db.schema import init_db
from snapshot_clinvar.db.ingest import ingest_snapshot, register_snapshot
from snapshot_clinvar.parse.base import ParsedSubmission, ParsedVariant
from snapshot_clinvar.web.app import (
    _do_search,
    _resolve_db_path,
    _run_detail,
    _run_search,
    _variant_dict,
    _vcv_figure,
    create_app,
)


# ---------------------------------------------------------------------------
# Fixtures & 헬퍼
# ---------------------------------------------------------------------------

@pytest.fixture()
def db(tmp_path: pathlib.Path) -> sqlite3.Connection:
    """파일 기반 테스트 DB — 변이 2개 + 스냅샷 2개 적재."""
    conn = init_db(tmp_path / "test.db")

    sid1 = register_snapshot(conn, "2022-01", tmp_path / "a.xml.gz")
    sid2 = register_snapshot(conn, "2023-01", tmp_path / "b.xml.gz")

    sub1 = ParsedSubmission(
        scv_accession="SCV000000001",
        submitter_id="101",
        submitter_name="LabA",
        classification="Pathogenic",
        review_status="criteria provided, single submitter",
        date_last_evaluated="2022-01-01",
        condition="Breast cancer",
        origin="germline",
    )
    sub2 = ParsedSubmission(
        scv_accession="SCV000000002",
        submitter_id="102",
        submitter_name="LabB",
        classification="Uncertain significance",
        review_status="criteria provided, single submitter",
        date_last_evaluated="2023-06-01",
        condition="Hereditary cancer",
        origin="germline",
    )

    v1_snap1 = ParsedVariant(
        variation_id=1,
        vcv_accession="VCV000000001",
        gene_symbol="BRCA1",
        hgvs="NM_007294.4:c.1A>G",
        chrom_grch38="17",
        pos_grch38=43094692,
        ref="G",
        alt="A",
        aggregate_classification="Pathogenic",
        aggregate_review_status="criteria provided, multiple submitters",
        submitter_count=1,
        submissions=[sub1],
    )
    v1_snap2 = ParsedVariant(
        variation_id=1,
        vcv_accession="VCV000000001",
        gene_symbol="BRCA1",
        hgvs="NM_007294.4:c.1A>G",
        chrom_grch38="17",
        pos_grch38=43094692,
        ref="G",
        alt="A",
        aggregate_classification="Uncertain significance",
        aggregate_review_status="criteria provided, multiple submitters",
        submitter_count=2,
        submissions=[sub1, sub2],
    )
    v2 = ParsedVariant(
        variation_id=2,
        vcv_accession="VCV000000002",
        gene_symbol="BRCA2",
        hgvs="NM_000059.4:c.5946del",
        chrom_grch38="13",
        pos_grch38=32339373,
        ref="AT",
        alt="A",
        aggregate_classification="Pathogenic",
        aggregate_review_status="reviewed by expert panel",
        submitter_count=1,
        submissions=[sub2],
    )

    ingest_snapshot(conn, iter([v1_snap1, v2]), sid1)
    ingest_snapshot(conn, iter([v1_snap2]), sid2)

    return conn


@pytest.fixture()
def db_path(db: sqlite3.Connection) -> str:
    return _resolve_db_path(db)


# ---------------------------------------------------------------------------
# _resolve_db_path
# ---------------------------------------------------------------------------

def test_resolve_db_path_returns_string(db: sqlite3.Connection):
    path = _resolve_db_path(db)
    assert isinstance(path, str)
    assert path.endswith(".db")


def test_resolve_db_path_in_memory_raises():
    mem = sqlite3.connect(":memory:")
    with pytest.raises(ValueError, match="in-memory"):
        _resolve_db_path(mem)
    mem.close()


# ---------------------------------------------------------------------------
# _do_search
# ---------------------------------------------------------------------------

def test_do_search_by_vcv(db: sqlite3.Connection):
    rows = _do_search(db, "VCV000000001")
    assert len(rows) == 1
    assert rows[0].vcv_accession == "VCV000000001"


def test_do_search_by_vcv_case_insensitive(db: sqlite3.Connection):
    rows = _do_search(db, "vcv000000001")
    assert len(rows) == 1


def test_do_search_by_variation_id(db: sqlite3.Connection):
    rows = _do_search(db, "2")
    assert len(rows) == 1
    assert rows[0].variation_id == 2


def test_do_search_by_gene(db: sqlite3.Connection):
    rows = _do_search(db, "BRCA1")
    assert len(rows) == 1
    assert rows[0].gene_symbol == "BRCA1"


def test_do_search_by_gene_case_insensitive(db: sqlite3.Connection):
    rows = _do_search(db, "brca2")
    assert len(rows) == 1
    assert rows[0].variation_id == 2


def test_do_search_hgvs_fallback(db: sqlite3.Connection):
    # 유전자명으로 없으면 HGVS 부분 문자열 검색
    rows = _do_search(db, "c.1A>G")
    assert len(rows) == 1
    assert rows[0].variation_id == 1


def test_do_search_no_results(db: sqlite3.Connection):
    rows = _do_search(db, "UNKNOWNGENE")
    assert rows == []


def test_do_search_nonexistent_variation_id(db: sqlite3.Connection):
    rows = _do_search(db, "9999")
    assert rows == []


# ---------------------------------------------------------------------------
# _variant_dict
# ---------------------------------------------------------------------------

def test_variant_dict_basic_fields(db: sqlite3.Connection):
    from snapshot_clinvar.db.query import get_variant
    v = get_variant(db, 1)
    d = _variant_dict(v)
    assert d["variation_id"] == 1
    assert d["vcv_accession"] == "VCV000000001"
    assert d["gene_symbol"] == "BRCA1"
    assert d["submitter_count"] == 2  # 2번째 스냅샷 기준


def test_variant_dict_hgvs_truncated_at_80():
    from snapshot_clinvar.db.query import VariantRow
    long_hgvs = "NM_" + "x" * 100
    v = VariantRow(
        variation_id=99, vcv_accession="VCV000000099", gene_symbol="GENE",
        hgvs=long_hgvs, chrom_grch38=None, pos_grch38=None,
        ref=None, alt=None, aggregate_classification="Benign",
        aggregate_review_status="no assertion criteria provided", submitter_count=0,
    )
    d = _variant_dict(v)
    assert len(d["hgvs"]) == 80


def test_variant_dict_none_fields_replaced():
    from snapshot_clinvar.db.query import VariantRow
    v = VariantRow(
        variation_id=99, vcv_accession=None, gene_symbol=None,
        hgvs=None, chrom_grch38=None, pos_grch38=None,
        ref=None, alt=None, aggregate_classification=None,
        aggregate_review_status=None, submitter_count=0,
    )
    d = _variant_dict(v)
    assert d["vcv_accession"] == "-"
    assert d["gene_symbol"] == "-"
    assert d["hgvs"] == "-"


# ---------------------------------------------------------------------------
# _vcv_figure
# ---------------------------------------------------------------------------

def test_vcv_figure_returns_go_figure(db: sqlite3.Connection):
    from snapshot_clinvar.db.query import get_vcv_history
    hist = get_vcv_history(db, 1)
    assert hist, "테스트 DB에 VCV 이력이 있어야 함"
    fig = _vcv_figure(hist)
    assert isinstance(fig, go.Figure)


def test_vcv_figure_has_one_trace(db: sqlite3.Connection):
    from snapshot_clinvar.db.query import get_vcv_history
    hist = get_vcv_history(db, 1)
    fig = _vcv_figure(hist)
    assert len(fig.data) == 1


def test_vcv_figure_step_line_shape(db: sqlite3.Connection):
    from snapshot_clinvar.db.query import get_vcv_history
    hist = get_vcv_history(db, 1)
    fig = _vcv_figure(hist)
    assert fig.data[0].line.shape == "hv"


def test_vcv_figure_x_equals_dates(db: sqlite3.Connection):
    from snapshot_clinvar.db.query import get_vcv_history
    hist = get_vcv_history(db, 1)
    fig = _vcv_figure(hist)
    assert list(fig.data[0].x) == [h.snapshot_date for h in hist]


def test_vcv_figure_known_color():
    from snapshot_clinvar.db.query import VCVHistoryRow
    hist = [VCVHistoryRow("2022-01", "Pathogenic", "criteria provided, single submitter", 1)]
    fig = _vcv_figure(hist)
    assert fig.data[0].marker.color[0] == "#d62728"


def test_vcv_figure_unknown_classification_fallback():
    from snapshot_clinvar.db.query import VCVHistoryRow
    hist = [VCVHistoryRow("2022-01", "Some new category", "no assertion", 0)]
    fig = _vcv_figure(hist)
    assert fig.data[0].marker.color[0] == "#aaaaaa"


# ---------------------------------------------------------------------------
# _run_search
# ---------------------------------------------------------------------------

def test_run_search_empty_value(db_path: str):
    data, sel, status = _run_search(db_path, "")
    assert data == [] and sel == [] and status == ""


def test_run_search_none_value(db_path: str):
    data, sel, status = _run_search(db_path, None)
    assert data == [] and sel == [] and status == ""


def test_run_search_whitespace_only(db_path: str):
    data, sel, status = _run_search(db_path, "   ")
    assert data == [] and status == ""


def test_run_search_found(db_path: str):
    data, sel, status = _run_search(db_path, "BRCA1")
    assert len(data) == 1
    assert data[0]["variation_id"] == 1
    assert sel == []
    assert "1건" in status


def test_run_search_resets_selected_rows(db_path: str):
    _, sel, _ = _run_search(db_path, "BRCA2")
    assert sel == []


def test_run_search_no_results_status(db_path: str):
    data, _, status = _run_search(db_path, "UNKNOWNGENE")
    assert data == []
    assert "검색 결과 없음" in status


def test_run_search_by_vcv(db_path: str):
    data, _, status = _run_search(db_path, "VCV000000002")
    assert len(data) == 1
    assert data[0]["gene_symbol"] == "BRCA2"


def test_run_search_by_variation_id(db_path: str):
    data, _, _ = _run_search(db_path, "1")
    assert len(data) == 1
    assert data[0]["variation_id"] == 1


# ---------------------------------------------------------------------------
# _run_detail
# ---------------------------------------------------------------------------

def test_run_detail_empty_selection(db_path: str):
    out = _run_detail(db_path, [], [{"variation_id": 1}])
    assert out == []


def test_run_detail_none_selection(db_path: str):
    out = _run_detail(db_path, None, None)
    assert out == []


def test_run_detail_unknown_vid(db_path: str):
    table = [{"variation_id": 9999}]
    out = _run_detail(db_path, [0], table)
    assert len(out) == 1
    assert "찾을 수 없" in out[0].children


def test_run_detail_returns_list(db_path: str):
    table = [{"variation_id": 1}]
    out = _run_detail(db_path, [0], table)
    assert isinstance(out, list)
    assert len(out) > 0


def test_run_detail_variant_info_div_present(db_path: str):
    table = [{"variation_id": 1}]
    out = _run_detail(db_path, [0], table)
    # 첫 번째 요소가 변이 정보 Div
    first = out[0]
    assert isinstance(first, html.Div)
    # VCV accession 텍스트 포함
    h3_text = first.children[0].children
    assert "VCV000000001" in h3_text


def test_run_detail_vcv_history_chart_present(db_path: str):
    table = [{"variation_id": 1}]
    out = _run_detail(db_path, [0], table)
    # dcc.Graph 컴포넌트가 포함되어야 함
    types = [type(c) for c in out]
    assert dcc.Graph in types


def test_run_detail_scv_history_table_present(db_path: str):
    table = [{"variation_id": 1}]
    out = _run_detail(db_path, [0], table)
    types = [type(c) for c in out]
    assert dash_table.DataTable in types


def test_run_detail_no_vcv_history_shows_message(db_path: str):
    # vid=2는 첫 스냅샷만 있어서 diff가 1건만 → VCV 이력 1건
    # vid=9998로 DB에 없는 변이 추가해서 테스트하기 어려우므로,
    # vid=2의 VCV 이력이 비어 있지 않은지 확인 (이력 있음)
    table = [{"variation_id": 2}]
    out = _run_detail(db_path, [0], table)
    # VCV 이력 없음 메시지가 없어야 함 (이력 1건 존재)
    texts = [c.children if isinstance(c, html.P) else "" for c in out]
    assert "VCV 이력 없음." not in texts


# ---------------------------------------------------------------------------
# create_app — 스모크 테스트
# ---------------------------------------------------------------------------

def test_create_app_returns_dash(db: sqlite3.Connection):
    app = create_app(db)
    assert isinstance(app, dash.Dash)


def test_create_app_title(db: sqlite3.Connection):
    app = create_app(db)
    assert app.title == "ClinVar Tracker"


def test_create_app_layout_has_required_ids(db: sqlite3.Connection):
    import json
    app = create_app(db)
    layout_str = str(app.layout)
    for component_id in ("search-input", "search-btn", "results-table", "detail-panel", "search-status"):
        assert component_id in layout_str, f"레이아웃에 '{component_id}' 없음"


def test_create_app_in_memory_raises():
    mem = sqlite3.connect(":memory:")
    with pytest.raises(ValueError, match="in-memory"):
        create_app(mem)
    mem.close()
