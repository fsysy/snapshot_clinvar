from __future__ import annotations

import sqlite3
from dataclasses import dataclass


# ---------------------------------------------------------------------------
# 반환 타입
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class VariantRow:
    variation_id: int
    vcv_accession: str
    gene_symbol: str
    hgvs: str | None
    chrom_grch38: str | None
    pos_grch38: int | None
    ref: str | None
    alt: str | None
    aggregate_classification: str
    aggregate_review_status: str
    submitter_count: int


@dataclass(slots=True)
class VCVHistoryRow:
    snapshot_date: str          # 'YYYY-MM'
    aggregate_classification: str
    aggregate_review_status: str
    submitter_count: int


@dataclass(slots=True)
class SCVHistoryRow:
    snapshot_date: str          # 'YYYY-MM'
    scv_accession: str
    submitter_id: str | None
    submitter_name: str | None
    classification: str
    review_status: str
    date_last_evaluated: str | None
    condition: str | None
    origin: str | None


# ---------------------------------------------------------------------------
# 변이 조회
# ---------------------------------------------------------------------------

def get_variant(conn: sqlite3.Connection, variation_id: int) -> VariantRow | None:
    """VariationID로 variants 테이블의 최신 상태를 조회한다."""
    row = conn.execute(
        "SELECT * FROM variants WHERE variation_id = ?",
        (variation_id,),
    ).fetchone()
    return _to_variant_row(row) if row else None


def search_variants(
    conn: sqlite3.Connection,
    *,
    gene_symbol: str | None = None,
    vcv_accession: str | None = None,
    hgvs_substr: str | None = None,
    limit: int = 100,
) -> list[VariantRow]:
    """변이 검색. 조건이 여럿이면 AND로 결합한다.

    - gene_symbol: 정확 일치 (대소문자 무시)
    - vcv_accession: 정확 일치
    - hgvs_substr: HGVS 컬럼 부분 문자열 검색
    """
    clauses: list[str] = []
    params: list = []

    if gene_symbol is not None:
        clauses.append("gene_symbol = ? COLLATE NOCASE")
        params.append(gene_symbol)
    if vcv_accession is not None:
        clauses.append("vcv_accession = ?")
        params.append(vcv_accession)
    if hgvs_substr is not None:
        clauses.append("hgvs LIKE ?")
        params.append(f"%{hgvs_substr}%")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)

    rows = conn.execute(
        f"SELECT * FROM variants {where} ORDER BY variation_id LIMIT ?",
        params,
    ).fetchall()
    return [_to_variant_row(r) for r in rows]


# ---------------------------------------------------------------------------
# VCV 시간 추이
# ---------------------------------------------------------------------------

def get_vcv_history(
    conn: sqlite3.Connection,
    variation_id: int,
) -> list[VCVHistoryRow]:
    """VariationID에 대한 aggregate classification 변경 이력을 시간순으로 반환한다."""
    rows = conn.execute(
        """
        SELECT s.snapshot_date,
               vh.aggregate_classification,
               vh.aggregate_review_status,
               vh.submitter_count
        FROM variation_history vh
        JOIN snapshots s ON s.snapshot_id = vh.snapshot_id
        WHERE vh.variation_id = ?
        ORDER BY s.snapshot_date
        """,
        (variation_id,),
    ).fetchall()
    return [
        VCVHistoryRow(
            snapshot_date=r["snapshot_date"],
            aggregate_classification=r["aggregate_classification"],
            aggregate_review_status=r["aggregate_review_status"],
            submitter_count=r["submitter_count"],
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# SCV 시간 추이
# ---------------------------------------------------------------------------

def get_scv_history(
    conn: sqlite3.Connection,
    variation_id: int,
) -> list[SCVHistoryRow]:
    """VariationID에 속한 모든 SCV의 분류 변경 이력을 (날짜, SCV) 순으로 반환한다."""
    rows = conn.execute(
        """
        SELECT s.snapshot_date,
               sh.scv_accession,
               sh.submitter_id,
               sub.submitter_name,
               sh.classification,
               sh.review_status,
               sh.date_last_evaluated,
               sh.condition,
               sh.origin
        FROM submission_history sh
        JOIN snapshots s ON s.snapshot_id = sh.snapshot_id
        LEFT JOIN submitters sub ON sub.submitter_id = sh.submitter_id
        WHERE sh.variation_id = ?
        ORDER BY s.snapshot_date, sh.scv_accession
        """,
        (variation_id,),
    ).fetchall()
    return [_to_scv_row(r) for r in rows]


def get_scv_history_by_accession(
    conn: sqlite3.Connection,
    scv_accession: str,
) -> list[SCVHistoryRow]:
    """SCV accession 단위의 분류 변경 이력을 시간순으로 반환한다."""
    rows = conn.execute(
        """
        SELECT s.snapshot_date,
               sh.scv_accession,
               sh.submitter_id,
               sub.submitter_name,
               sh.classification,
               sh.review_status,
               sh.date_last_evaluated,
               sh.condition,
               sh.origin
        FROM submission_history sh
        JOIN snapshots s ON s.snapshot_id = sh.snapshot_id
        LEFT JOIN submitters sub ON sub.submitter_id = sh.submitter_id
        WHERE sh.scv_accession = ?
        ORDER BY s.snapshot_date
        """,
        (scv_accession,),
    ).fetchall()
    return [_to_scv_row(r) for r in rows]


# ---------------------------------------------------------------------------
# 스냅샷 인벤토리
# ---------------------------------------------------------------------------

def list_snapshots(conn: sqlite3.Connection) -> list[dict]:
    """등록된 스냅샷 목록을 날짜 순으로 반환한다."""
    rows = conn.execute(
        "SELECT snapshot_id, snapshot_date, file_path, md5, ingested_at FROM snapshots ORDER BY snapshot_date"
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 내부 변환 헬퍼
# ---------------------------------------------------------------------------

def _to_variant_row(r) -> VariantRow:
    return VariantRow(
        variation_id=r["variation_id"],
        vcv_accession=r["vcv_accession"],
        gene_symbol=r["gene_symbol"],
        hgvs=r["hgvs"],
        chrom_grch38=r["chrom_grch38"],
        pos_grch38=r["pos_grch38"],
        ref=r["ref"],
        alt=r["alt"],
        aggregate_classification=r["aggregate_classification"],
        aggregate_review_status=r["aggregate_review_status"],
        submitter_count=r["submitter_count"],
    )


def _to_scv_row(r) -> SCVHistoryRow:
    return SCVHistoryRow(
        snapshot_date=r["snapshot_date"],
        scv_accession=r["scv_accession"],
        submitter_id=r["submitter_id"],
        submitter_name=r["submitter_name"],
        classification=r["classification"],
        review_status=r["review_status"],
        date_last_evaluated=r["date_last_evaluated"],
        condition=r["condition"],
        origin=r["origin"],
    )
