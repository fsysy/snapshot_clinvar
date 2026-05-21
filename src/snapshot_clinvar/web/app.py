from __future__ import annotations

import sqlite3
from pathlib import Path

import dash
import plotly.graph_objects as go
from dash import Input, Output, State, dash_table, dcc, html

from snapshot_clinvar.db.query import (
    get_variant,
    get_vcv_history,
    get_scv_history,
    search_variants,
)

_CLSF_COLOR: dict[str, str] = {
    "Pathogenic": "#d62728",
    "Likely pathogenic": "#ff7f0e",
    "Pathogenic/Likely pathogenic": "#e05010",
    "Uncertain significance": "#7f7f7f",
    "Likely benign": "#17becf",
    "Benign": "#1f77b4",
    "Benign/Likely benign": "#1fa0cc",
    "Conflicting interpretations of pathogenicity": "#9467bd",
    "Conflicting classifications of pathogenicity": "#9467bd",
}

_RESULTS_COLS = [
    {"name": "VariationID", "id": "variation_id"},
    {"name": "VCV", "id": "vcv_accession"},
    {"name": "Gene", "id": "gene_symbol"},
    {"name": "HGVS", "id": "hgvs"},
    {"name": "Classification", "id": "aggregate_classification"},
    {"name": "Review Status", "id": "aggregate_review_status"},
    {"name": "Submitters", "id": "submitter_count"},
]

_SCV_COLS = [
    {"name": "날짜", "id": "snapshot_date"},
    {"name": "SCV", "id": "scv_accession"},
    {"name": "Classification", "id": "classification"},
    {"name": "Review Status", "id": "review_status"},
    {"name": "Submitter", "id": "submitter_name"},
]

_CELL_STYLE = {"textAlign": "left", "padding": "6px 10px", "fontSize": "13px",
               "fontFamily": "monospace", "maxWidth": "300px", "overflow": "hidden",
               "textOverflow": "ellipsis"}
_HEADER_STYLE = {"fontWeight": "600", "backgroundColor": "#f0f0f0",
                 "fontFamily": "sans-serif", "fontSize": "13px"}


# ---------------------------------------------------------------------------
# 앱 팩토리
# ---------------------------------------------------------------------------

def create_app(db: sqlite3.Connection) -> dash.Dash:
    """Plotly-Dash 앱을 생성해 반환한다.

    Args:
        db: init_db()로 열린 SQLite 연결 (파일 DB 필요 — in-memory 불가).
    """
    db_path = _resolve_db_path(db)

    app = dash.Dash(__name__, title="ClinVar Tracker")
    app.layout = _build_layout()

    @app.callback(
        Output("results-table", "data"),
        Output("results-table", "selected_rows"),
        Output("search-status", "children"),
        Input("search-btn", "n_clicks"),
        Input("search-input", "n_submit"),
        State("search-input", "value"),
        prevent_initial_call=True,
    )
    def update_results(_btn, _enter, search_value):
        return _run_search(db_path, search_value)

    @app.callback(
        Output("detail-panel", "children"),
        Input("results-table", "selected_rows"),
        State("results-table", "data"),
        prevent_initial_call=True,
    )
    def update_detail(selected_rows, table_data):
        return _run_detail(db_path, selected_rows, table_data)

    return app


# ---------------------------------------------------------------------------
# 콜백 로직 (테스트 가능하도록 모듈 레벨로 분리)
# ---------------------------------------------------------------------------

def _run_search(
    db_path: str,
    search_value: str | None,
) -> tuple[list, list, str]:
    """검색 콜백 로직. (data, selected_rows, status_text) 반환."""
    if not search_value or not search_value.strip():
        return [], [], ""
    query = search_value.strip()
    conn = _open(db_path)
    try:
        rows = _do_search(conn, query)
    finally:
        conn.close()
    if not rows:
        return [], [], f"검색 결과 없음: {query!r}"
    return [_variant_dict(r) for r in rows], [], f"{len(rows)}건 검색됨"


def _run_detail(
    db_path: str,
    selected_rows: list | None,
    table_data: list | None,
) -> list:
    """상세 패널 콜백 로직. Dash 컴포넌트 리스트 반환."""
    if not selected_rows or not table_data:
        return []
    row = table_data[selected_rows[0]]
    vid = int(row["variation_id"])

    conn = _open(db_path)
    try:
        variant = get_variant(conn, vid)
        vcv_hist = get_vcv_history(conn, vid)
        scv_hist = get_scv_history(conn, vid)
    finally:
        conn.close()

    if variant is None:
        return [html.P("변이 정보를 찾을 수 없습니다.")]

    out: list = []

    loc = f"{variant.chrom_grch38}:{variant.pos_grch38}" if variant.chrom_grch38 else "-"
    allele = f"  {variant.ref}>{variant.alt}" if variant.ref else ""
    out.append(html.Div([
        html.H3(f"{variant.vcv_accession}  ·  {variant.gene_symbol or '-'}",
                style={"margin": "0 0 8px"}),
        _info_row("HGVS", variant.hgvs or "-"),
        _info_row("GRCh38", f"{loc}{allele}"),
        _info_row("분류", variant.aggregate_classification),
        _info_row("Review status", variant.aggregate_review_status),
        _info_row("Submitter 수", str(variant.submitter_count)),
    ], style={"backgroundColor": "#f4f6f8", "padding": "16px 20px",
              "borderRadius": "6px", "marginTop": "24px", "marginBottom": "8px"}))

    if vcv_hist:
        out.append(html.H3("VCV 분류 변경 이력", style={"marginTop": "24px"}))
        out.append(dcc.Graph(figure=_vcv_figure(vcv_hist),
                             style={"height": "320px"}, config={"displayModeBar": False}))
    else:
        out.append(html.P("VCV 이력 없음.", style={"color": "#888"}))

    if scv_hist:
        out.append(html.H3(f"SCV 분류 변경 이력  ({len(scv_hist)}건)",
                            style={"marginTop": "24px"}))
        out.append(dash_table.DataTable(
            columns=_SCV_COLS,
            data=[{
                "snapshot_date": h.snapshot_date,
                "scv_accession": h.scv_accession,
                "classification": h.classification,
                "review_status": h.review_status,
                "submitter_name": h.submitter_name or "-",
            } for h in scv_hist],
            page_size=15,
            style_table={"overflowX": "auto"},
            style_cell=_CELL_STYLE,
            style_header=_HEADER_STYLE,
            style_data_conditional=[{
                "if": {"row_index": "odd"}, "backgroundColor": "#fafafa",
            }],
        ))

    return out


# ---------------------------------------------------------------------------
# 레이아웃
# ---------------------------------------------------------------------------

def _build_layout() -> html.Div:
    return html.Div([
        html.H1("ClinVar 변이 분류 추적기",
                style={"margin": "24px 0 4px", "fontSize": "22px"}),
        html.P("변이 검색 후 행을 클릭하면 분류 이력을 확인할 수 있습니다.",
               style={"color": "#555", "margin": "0 0 16px", "fontSize": "14px"}),

        html.Div([
            dcc.Input(
                id="search-input",
                type="text",
                debounce=False,
                n_submit=0,
                placeholder="유전자명 · VCV000xxxxx · VariationID(숫자) · HGVS 키워드",
                style={"width": "420px", "padding": "8px 12px", "fontSize": "14px",
                       "border": "1px solid #ccc", "borderRadius": "4px"},
            ),
            html.Button("검색", id="search-btn", n_clicks=0,
                        style={"marginLeft": "8px", "padding": "8px 18px",
                               "fontSize": "14px", "cursor": "pointer"}),
            html.Span(id="search-status",
                      style={"marginLeft": "12px", "fontSize": "13px", "color": "#666"}),
        ], style={"marginBottom": "16px", "display": "flex", "alignItems": "center"}),

        dash_table.DataTable(
            id="results-table",
            columns=_RESULTS_COLS,
            data=[],
            row_selectable="single",
            selected_rows=[],
            page_size=20,
            style_table={"overflowX": "auto"},
            style_cell=_CELL_STYLE,
            style_header=_HEADER_STYLE,
            style_data_conditional=[{
                "if": {"row_index": "odd"}, "backgroundColor": "#fafafa",
            }, {
                "if": {"state": "selected"}, "backgroundColor": "#d0e8ff",
            }],
        ),

        html.Div(id="detail-panel"),

    ], style={"maxWidth": "1280px", "margin": "0 auto", "padding": "0 28px 48px",
              "fontFamily": "sans-serif"})


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------

def _resolve_db_path(db: sqlite3.Connection) -> str:
    row = db.execute("PRAGMA database_list").fetchone()
    path = row[2]
    if not path:
        raise ValueError("in-memory DB는 웹 대시보드에서 지원하지 않습니다. 파일 경로를 사용하세요.")
    return path


def _open(db_path: str) -> sqlite3.Connection:
    from snapshot_clinvar.db.schema import init_db
    return init_db(Path(db_path))


def _do_search(conn: sqlite3.Connection, query: str) -> list:
    if query.upper().startswith("VCV"):
        return search_variants(conn, vcv_accession=query.upper())
    if query.isdigit():
        v = get_variant(conn, int(query))
        return [v] if v else []
    results = search_variants(conn, gene_symbol=query)
    if not results:
        results = search_variants(conn, hgvs_substr=query)
    return results


def _variant_dict(v) -> dict:
    return {
        "variation_id": v.variation_id,
        "vcv_accession": v.vcv_accession or "-",
        "gene_symbol": v.gene_symbol or "-",
        "hgvs": (v.hgvs or "-")[:80],
        "aggregate_classification": v.aggregate_classification or "-",
        "aggregate_review_status": v.aggregate_review_status or "-",
        "submitter_count": v.submitter_count,
    }


def _vcv_figure(vcv_hist) -> go.Figure:
    dates = [h.snapshot_date for h in vcv_hist]
    classes = [h.aggregate_classification for h in vcv_hist]
    colors = [_CLSF_COLOR.get(c, "#aaaaaa") for c in classes]

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=dates,
        y=classes,
        mode="lines+markers",
        line={"shape": "hv", "color": "#888888", "width": 2},
        marker={"color": colors, "size": 11, "line": {"color": "#333", "width": 1}},
        text=[f"{d}  →  {c}" for d, c in zip(dates, classes)],
        hovertemplate="%{text}<extra></extra>",
    ))
    fig.update_layout(
        margin={"l": 20, "r": 20, "t": 12, "b": 40},
        xaxis_title="Snapshot",
        yaxis_title="",
        plot_bgcolor="white",
        paper_bgcolor="white",
        xaxis={"showgrid": False, "tickangle": -30},
        yaxis={"showgrid": True, "gridcolor": "#eee"},
    )
    return fig


def _info_row(label: str, value: str) -> html.P:
    return html.P([html.B(f"{label}: "), value],
                  style={"margin": "4px 0", "fontSize": "14px"})
