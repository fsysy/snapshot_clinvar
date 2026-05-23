from __future__ import annotations

import json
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

_DIR_COLORS = {
    "overall": "#555555",
    "pathogenic": "#d62728",
    "benign": "#1f77b4",
}

_GENE_PALETTE = [
    "#2ca02c", "#ff7f0e", "#9467bd", "#8c564b",
    "#e377c2", "#bcbd22", "#17becf", "#aec7e8",
]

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

_GENE_TABLE_COLS = [
    {"name": "Gene", "id": "gene_symbol"},
    {"name": "대상", "id": "n_total", "type": "numeric"},
    {"name": "Resolved", "id": "n_resolved", "type": "numeric"},
    {"name": "Resolve율", "id": "resolve_pct", "type": "numeric"},
    {"name": "중앙값(yr)", "id": "median_str"},
    {"name": "1yr%", "id": "at_1yr_pct", "type": "numeric"},
    {"name": "3yr%", "id": "at_3yr_pct", "type": "numeric"},
    {"name": "5yr%", "id": "at_5yr_pct", "type": "numeric"},
]

_CELL_STYLE = {
    "textAlign": "left", "padding": "6px 10px", "fontSize": "13px",
    "fontFamily": "monospace", "maxWidth": "300px", "overflow": "hidden",
    "textOverflow": "ellipsis",
}
_HEADER_STYLE = {
    "fontWeight": "600", "backgroundColor": "#f0f0f0",
    "fontFamily": "sans-serif", "fontSize": "13px",
}


# ---------------------------------------------------------------------------
# 앱 팩토리
# ---------------------------------------------------------------------------

def create_app(db: sqlite3.Connection) -> dash.Dash:
    db_path = _resolve_db_path(db)

    app = dash.Dash(__name__, title="ClinVar Tracker")
    app.layout = _build_layout()

    # ── Tab 1: 변이 검색 콜백 ──────────────────────────────────────────────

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

    # ── Tab 2: 재평가 분석 콜백 ────────────────────────────────────────────

    @app.callback(
        Output("analyze-store", "data"),
        Output("analyze-status", "children"),
        Output("gene-dropdown", "options"),
        Input("analyze-btn", "n_clicks"),
        State("analyze-since", "value"),
        State("analyze-min-variants", "value"),
        prevent_initial_call=True,
    )
    def run_analysis(n_clicks, since, min_variants):
        return _run_analysis(db_path, since or "2019", min_variants or 10)

    @app.callback(
        Output("km-figure", "figure"),
        Output("gene-table", "data"),
        Input("analyze-store", "data"),
        Input("gene-dropdown", "value"),
        prevent_initial_call=True,
    )
    def update_km_figure(store_data, selected_genes):
        if not store_data:
            return go.Figure(), []
        return (
            _km_figure(store_data, selected_genes or []),
            _gene_table_rows(store_data),
        )

    return app


# ---------------------------------------------------------------------------
# Tab 2 콜백 로직
# ---------------------------------------------------------------------------

def _run_analysis(
    db_path: str,
    since: str,
    min_variants: int,
) -> tuple[dict | None, str, list]:
    """분석 실행 → Store 데이터 + 상태 메시지 + 유전자 드롭다운 옵션 반환."""
    from snapshot_clinvar.analyze.cohort import build_vus_cohort
    from snapshot_clinvar.analyze.survival import (
        compute_overall, compute_by_direction, compute_gene_breakdown,
    )

    conn = _open(db_path)
    try:
        cohort = build_vus_cohort(conn, since_year=since)
    finally:
        conn.close()

    if cohort.empty:
        return None, f"코호트 데이터 없음 (since={since})", []

    overall = compute_overall(cohort)
    by_dir = compute_by_direction(cohort)
    gene_df = compute_gene_breakdown(cohort, min_variants=int(min_variants))

    store: dict = {
        "since": since,
        "overall": _km_to_dict(overall, cohort),
        "pathogenic": _km_to_dict(by_dir["pathogenic"],
                                   cohort[cohort["resolve_direction"].isin(["pathogenic"]) | ~cohort["event"]]),
        "benign": _km_to_dict(by_dir["benign"],
                               cohort[cohort["resolve_direction"].isin(["benign"]) | ~cohort["event"]]),
        "genes": {},
        "gene_table": [],
    }

    # 유전자별 KM 곡선 데이터 저장 (상위 50개)
    from snapshot_clinvar.analyze.survival import _fit as _km_fit
    top_genes = gene_df.head(50)["gene_symbol"].tolist()
    for gene in top_genes:
        sub = cohort[cohort["gene_symbol"] == gene]
        km = _km_fit(sub, label=gene)
        store["genes"][gene] = _km_to_dict(km, sub)

    # 유전자 테이블
    store["gene_table"] = _gene_df_to_records(gene_df)

    n = len(cohort)
    resolved = int(cohort["event"].sum())
    msg = f"완료 — {n:,}개 변이, {resolved:,}개 resolve ({resolved/n:.1%})"

    options = [{"label": g, "value": g} for g in top_genes]
    return store, msg, options


def _km_to_dict(km, _df=None) -> dict:
    """KMResult → JSON 직렬화 가능한 dict (KM 곡선 데이터 포함)."""
    sf = km.kmf.survival_function_
    ci = km.kmf.confidence_interval_

    times = sf.index.tolist()
    survival = sf.iloc[:, 0].tolist()

    ci_lower = ci.iloc[:, 0].tolist() if ci is not None and len(ci.columns) >= 1 else []
    ci_upper = ci.iloc[:, 1].tolist() if ci is not None and len(ci.columns) >= 2 else []

    return {
        "n_total": km.n_total,
        "n_resolved": km.n_resolved,
        "resolve_rate": round(km.resolve_rate, 4),
        "median_years": km.median_years,
        "at_1yr": km.at_1yr,
        "at_2yr": km.at_2yr,
        "at_3yr": km.at_3yr,
        "at_5yr": km.at_5yr,
        "times": times,
        "survival": survival,
        "ci_lower": ci_lower,
        "ci_upper": ci_upper,
    }


def _gene_df_to_records(gene_df) -> list[dict]:
    records = []
    for _, row in gene_df.iterrows():
        med = row["median_years"]
        records.append({
            "gene_symbol": row["gene_symbol"],
            "n_total": int(row["n_total"]),
            "n_resolved": int(row["n_resolved"]),
            "resolve_pct": round(row["resolve_rate"] * 100, 1),
            "median_str": f"{med:.1f}" if (med and med == med) else ">obs",
            "at_1yr_pct": round(row["at_1yr"] * 100, 1),
            "at_3yr_pct": round(row["at_3yr"] * 100, 1),
            "at_5yr_pct": round(row["at_5yr"] * 100, 1),
        })
    return records


def _gene_table_rows(store_data: dict) -> list[dict]:
    return store_data.get("gene_table", [])


# ---------------------------------------------------------------------------
# Plotly 그림 생성
# ---------------------------------------------------------------------------

def _km_figure(store_data: dict, selected_genes: list[str]) -> go.Figure:
    """누적 resolve율 KM 곡선 (y축: 1 - survival)."""
    fig = go.Figure()

    _add_km_trace(fig, store_data["overall"], "전체 VUS", _DIR_COLORS["overall"],
                  dash="solid", show_ci=True)
    _add_km_trace(fig, store_data["pathogenic"], "→ P/LP", _DIR_COLORS["pathogenic"],
                  dash="dot", show_ci=False)
    _add_km_trace(fig, store_data["benign"], "→ B/LB", _DIR_COLORS["benign"],
                  dash="dash", show_ci=False)

    for i, gene in enumerate(selected_genes):
        if gene in store_data.get("genes", {}):
            color = _GENE_PALETTE[i % len(_GENE_PALETTE)]
            _add_km_trace(fig, store_data["genes"][gene], gene, color,
                          dash="solid", show_ci=False)

    fig.update_layout(
        margin={"l": 50, "r": 20, "t": 20, "b": 50},
        xaxis_title="경과 시간 (년)",
        yaxis_title="누적 Resolve율 (%)",
        yaxis_tickformat=".0%",
        plot_bgcolor="white",
        paper_bgcolor="white",
        xaxis={"showgrid": True, "gridcolor": "#eee"},
        yaxis={"showgrid": True, "gridcolor": "#eee", "range": [0, 1]},
        legend={"orientation": "v", "x": 1.01, "y": 1},
        hovermode="x unified",
    )
    return fig


def _add_km_trace(
    fig: go.Figure,
    km_dict: dict,
    name: str,
    color: str,
    dash: str = "solid",
    show_ci: bool = False,
) -> None:
    times = km_dict["times"]
    resolve = [1.0 - s for s in km_dict["survival"]]

    # 기준선 추가 (t=0에서 시작)
    if times and times[0] > 0:
        times = [0.0] + times
        resolve = [0.0] + resolve

    n = km_dict["n_total"]
    resolved = km_dict["n_resolved"]
    med = km_dict.get("median_years")
    med_str = f"{med:.1f}yr" if (med and med == med) else ">obs"
    hover = f"<b>{name}</b><br>n={n:,}, resolved={resolved:,}<br>중앙값={med_str}"

    fig.add_trace(go.Scatter(
        x=times, y=resolve,
        mode="lines",
        name=name,
        line={"color": color, "width": 2, "dash": dash, "shape": "hv"},
        hovertemplate=hover + "<extra></extra>",
    ))

    if show_ci and km_dict.get("ci_lower") and km_dict.get("ci_upper"):
        ci_times = km_dict["times"]
        ci_low = [1.0 - v for v in km_dict["ci_upper"]]   # 생존율 CI → resolve율 CI (반전)
        ci_high = [1.0 - v for v in km_dict["ci_lower"]]
        if ci_times and ci_times[0] > 0:
            ci_times = [0.0] + ci_times
            ci_low = [0.0] + ci_low
            ci_high = [0.0] + ci_high
        fig.add_trace(go.Scatter(
            x=ci_times + ci_times[::-1],
            y=ci_high + ci_low[::-1],
            fill="toself",
            fillcolor=color,
            opacity=0.12,
            line={"width": 0},
            name=f"{name} 95% CI",
            showlegend=False,
            hoverinfo="skip",
        ))


# ---------------------------------------------------------------------------
# 레이아웃
# ---------------------------------------------------------------------------

def _build_layout() -> html.Div:
    return html.Div([
        html.H1("ClinVar 변이 분류 추적기",
                style={"margin": "24px 0 4px", "fontSize": "22px"}),

        dcc.Tabs(id="main-tabs", value="tab-search", children=[

            # ── Tab 1: 변이 검색 ──────────────────────────────────────────
            dcc.Tab(label="변이 검색", value="tab-search", children=[
                html.Div([
                    html.P("변이 검색 후 행을 클릭하면 분류 이력을 확인할 수 있습니다.",
                           style={"color": "#555", "margin": "16px 0 12px", "fontSize": "14px"}),

                    html.Div([
                        dcc.Input(
                            id="search-input", type="text", debounce=False, n_submit=0,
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
                        columns=_RESULTS_COLS, data=[],
                        row_selectable="single", selected_rows=[],
                        page_size=20,
                        style_table={"overflowX": "auto"},
                        style_cell=_CELL_STYLE, style_header=_HEADER_STYLE,
                        style_data_conditional=[
                            {"if": {"row_index": "odd"}, "backgroundColor": "#fafafa"},
                            {"if": {"state": "selected"}, "backgroundColor": "#d0e8ff"},
                        ],
                    ),

                    html.Div(id="detail-panel"),
                ], style={"padding": "0 0 40px"}),
            ]),

            # ── Tab 2: 재평가 주기 분석 ───────────────────────────────────
            dcc.Tab(label="재평가 주기 분석", value="tab-analyze", children=[
                dcc.Store(id="analyze-store"),
                html.Div([
                    html.P(
                        "VUS 코호트의 Kaplan-Meier 생존분석으로 임상 재평가 권고 주기를 산출합니다.",
                        style={"color": "#555", "margin": "16px 0 12px", "fontSize": "14px"},
                    ),

                    # 파라미터 + 실행 버튼
                    html.Div([
                        html.Label("코호트 시작 연도", style={"fontSize": "13px", "marginRight": "6px"}),
                        dcc.Input(
                            id="analyze-since", type="text", value="2019",
                            style={"width": "70px", "padding": "6px 8px", "fontSize": "14px",
                                   "border": "1px solid #ccc", "borderRadius": "4px"},
                        ),
                        html.Label("유전자별 최소 변이 수", style={"fontSize": "13px",
                                                                   "margin": "0 6px 0 16px"}),
                        dcc.Input(
                            id="analyze-min-variants", type="number", value=50, min=1, max=1000,
                            style={"width": "70px", "padding": "6px 8px", "fontSize": "14px",
                                   "border": "1px solid #ccc", "borderRadius": "4px"},
                        ),
                        html.Button("분석 실행", id="analyze-btn", n_clicks=0,
                                    style={"marginLeft": "16px", "padding": "8px 20px",
                                           "fontSize": "14px", "cursor": "pointer",
                                           "backgroundColor": "#4a90d9", "color": "white",
                                           "border": "none", "borderRadius": "4px"}),
                        html.Span(id="analyze-status",
                                  style={"marginLeft": "12px", "fontSize": "13px", "color": "#666"}),
                    ], style={"display": "flex", "alignItems": "center", "marginBottom": "20px",
                              "flexWrap": "wrap", "gap": "4px"}),

                    dcc.Loading(type="circle", children=[
                        # KM 곡선
                        html.H3("전체 KM 곡선  (전체 VUS · →P/LP · →B/LB)",
                                style={"fontSize": "15px", "margin": "0 0 8px"}),
                        dcc.Graph(
                            id="km-figure",
                            figure=go.Figure(),
                            style={"height": "400px"},
                            config={"displayModeBar": True, "modeBarButtonsToRemove": ["lasso2d", "select2d"]},
                        ),
                    ]),

                    # 유전자 선택 드롭다운
                    html.Div([
                        html.Label("유전자별 곡선 오버레이",
                                   style={"fontSize": "13px", "fontWeight": "600",
                                          "marginBottom": "6px", "display": "block"}),
                        dcc.Dropdown(
                            id="gene-dropdown",
                            options=[], value=None, multi=True,
                            placeholder="유전자 선택 (복수 가능)…",
                            style={"fontSize": "14px"},
                        ),
                    ], style={"marginTop": "16px", "marginBottom": "24px"}),

                    # 유전자별 통계 테이블
                    html.H3("유전자별 상세 통계",
                            style={"fontSize": "15px", "margin": "0 0 8px"}),
                    dash_table.DataTable(
                        id="gene-table",
                        columns=_GENE_TABLE_COLS, data=[],
                        page_size=20,
                        sort_action="native",
                        style_table={"overflowX": "auto"},
                        style_cell=_CELL_STYLE, style_header=_HEADER_STYLE,
                        style_data_conditional=[
                            {"if": {"row_index": "odd"}, "backgroundColor": "#fafafa"},
                        ],
                    ),
                ], style={"padding": "0 0 40px"}),
            ]),

        ], style={"marginTop": "8px"}),

    ], style={"maxWidth": "1280px", "margin": "0 auto", "padding": "0 28px 48px",
              "fontFamily": "sans-serif"})


# ---------------------------------------------------------------------------
# Tab 1 콜백 로직
# ---------------------------------------------------------------------------

def _run_search(db_path: str, search_value: str | None) -> tuple[list, list, str]:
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


def _run_detail(db_path: str, selected_rows: list | None, table_data: list | None) -> list:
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
            style_cell=_CELL_STYLE, style_header=_HEADER_STYLE,
            style_data_conditional=[{"if": {"row_index": "odd"}, "backgroundColor": "#fafafa"}],
        ))

    return out


# ---------------------------------------------------------------------------
# 공통 헬퍼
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
        x=dates, y=classes,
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
