from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Iterator

from ..parse.base import ParsedSubmission, ParsedVariant

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 스냅샷 등록
# ---------------------------------------------------------------------------

def register_snapshot(
    conn: sqlite3.Connection,
    snapshot_date: str,
    file_path: Path,
    md5: str | None = None,
) -> int:
    """snapshots 테이블에 스냅샷을 등록하고 snapshot_id를 반환한다.

    이미 등록된 날짜면 기존 row의 id를 반환한다 (멱등).
    """
    cur = conn.execute(
        "SELECT snapshot_id FROM snapshots WHERE snapshot_date = ?",
        (snapshot_date,),
    )
    row = cur.fetchone()
    if row:
        return row["snapshot_id"]

    cur = conn.execute(
        "INSERT INTO snapshots (snapshot_date, file_path, md5) VALUES (?, ?, ?)",
        (snapshot_date, str(file_path), md5),
    )
    conn.commit()
    return cur.lastrowid


# ---------------------------------------------------------------------------
# 메인 적재 함수
# ---------------------------------------------------------------------------

def ingest_snapshot(
    conn: sqlite3.Connection,
    variants: Iterator[ParsedVariant],
    snapshot_id: int,
) -> dict[str, int]:
    """파싱된 변이 스트림을 DB에 diff 방식으로 적재한다.

    Returns:
        {"variants_upserted": N, "vcv_diffs": N, "scv_diffs": N}
    """
    stats = {"variants_upserted": 0, "vcv_diffs": 0, "scv_diffs": 0}
    logger.info("적재 시작: snapshot_id=%d", snapshot_id)

    for variant in variants:
        _upsert_variant(conn, variant, snapshot_id, stats)

    conn.commit()
    logger.info(
        "적재 완료: snapshot_id=%d — variants=%d, vcv_diffs=%d, scv_diffs=%d",
        snapshot_id, stats["variants_upserted"], stats["vcv_diffs"], stats["scv_diffs"],
    )
    return stats


# ---------------------------------------------------------------------------
# VCV 단위 처리
# ---------------------------------------------------------------------------

def _upsert_variant(
    conn: sqlite3.Connection,
    v: ParsedVariant,
    snapshot_id: int,
    stats: dict[str, int],
) -> None:
    prev = conn.execute(
        "SELECT aggregate_classification, aggregate_review_status FROM variants WHERE variation_id = ?",
        (v.variation_id,),
    ).fetchone()

    # variants 테이블 upsert (최신 상태 갱신)
    conn.execute(
        """
        INSERT INTO variants (
            variation_id, vcv_accession, gene_symbol, hgvs,
            chrom_grch38, pos_grch38, ref, alt,
            aggregate_classification, aggregate_review_status,
            submitter_count, last_snapshot_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(variation_id) DO UPDATE SET
            vcv_accession            = excluded.vcv_accession,
            gene_symbol              = excluded.gene_symbol,
            hgvs                     = excluded.hgvs,
            chrom_grch38             = excluded.chrom_grch38,
            pos_grch38               = excluded.pos_grch38,
            ref                      = excluded.ref,
            alt                      = excluded.alt,
            aggregate_classification = excluded.aggregate_classification,
            aggregate_review_status  = excluded.aggregate_review_status,
            submitter_count          = excluded.submitter_count,
            last_snapshot_id         = excluded.last_snapshot_id
        """,
        (
            v.variation_id, v.vcv_accession, v.gene_symbol, v.hgvs,
            v.chrom_grch38, v.pos_grch38, v.ref, v.alt,
            v.aggregate_classification, v.aggregate_review_status,
            v.submitter_count, snapshot_id,
        ),
    )
    stats["variants_upserted"] += 1

    # VCV diff: classification 또는 review_status 변화 시에만 기록
    changed = (
        prev is None
        or prev["aggregate_classification"] != v.aggregate_classification
        or prev["aggregate_review_status"] != v.aggregate_review_status
    )
    if changed:
        conn.execute(
            """
            INSERT OR IGNORE INTO variation_history
                (variation_id, snapshot_id, aggregate_classification,
                 aggregate_review_status, submitter_count)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                v.variation_id, snapshot_id,
                v.aggregate_classification, v.aggregate_review_status,
                v.submitter_count,
            ),
        )
        stats["vcv_diffs"] += 1

    # SCV 처리
    for sub in v.submissions:
        _upsert_submission(conn, sub, v.variation_id, snapshot_id, stats)


# ---------------------------------------------------------------------------
# SCV 단위 처리
# ---------------------------------------------------------------------------

def _upsert_submission(
    conn: sqlite3.Connection,
    s: ParsedSubmission,
    variation_id: int,
    snapshot_id: int,
    stats: dict[str, int],
) -> None:
    # submitters 테이블 upsert
    if s.submitter_id:
        conn.execute(
            """
            INSERT INTO submitters (submitter_id, submitter_name)
            VALUES (?, ?)
            ON CONFLICT(submitter_id) DO UPDATE SET
                submitter_name = excluded.submitter_name
            WHERE excluded.submitter_name != ''
            """,
            (s.submitter_id, s.submitter_name),
        )

    prev = conn.execute(
        """
        SELECT classification, review_status
        FROM submission_history
        WHERE scv_accession = ?
        ORDER BY snapshot_id DESC
        LIMIT 1
        """,
        (s.scv_accession,),
    ).fetchone()

    changed = (
        prev is None
        or prev["classification"] != s.classification
        or prev["review_status"] != s.review_status
    )
    if changed:
        conn.execute(
            """
            INSERT OR IGNORE INTO submission_history
                (scv_accession, variation_id, submitter_id, snapshot_id,
                 classification, review_status, date_last_evaluated,
                 condition, origin)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                s.scv_accession, variation_id,
                s.submitter_id if s.submitter_id else None,
                snapshot_id,
                s.classification, s.review_status, s.date_last_evaluated,
                s.condition, s.origin,
            ),
        )
        stats["scv_diffs"] += 1
