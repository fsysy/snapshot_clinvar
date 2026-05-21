from __future__ import annotations

import sqlite3
from pathlib import Path


_DDL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- 처리된 스냅샷 인벤토리
CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id   INTEGER PRIMARY KEY,
    snapshot_date TEXT    NOT NULL UNIQUE,   -- 'YYYY-MM'
    file_path     TEXT    NOT NULL,
    md5           TEXT,
    ingested_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- submitter 메타데이터
CREATE TABLE IF NOT EXISTS submitters (
    submitter_id   TEXT PRIMARY KEY,          -- OrgID
    submitter_name TEXT NOT NULL DEFAULT ''
);

-- VCV 변이 메타데이터 최신 상태
CREATE TABLE IF NOT EXISTS variants (
    variation_id             INTEGER PRIMARY KEY,
    vcv_accession            TEXT    NOT NULL DEFAULT '',
    gene_symbol              TEXT    NOT NULL DEFAULT '',
    hgvs                     TEXT,
    chrom_grch38             TEXT,
    pos_grch38               INTEGER,
    ref                      TEXT,
    alt                      TEXT,
    aggregate_classification TEXT    NOT NULL DEFAULT '',
    aggregate_review_status  TEXT    NOT NULL DEFAULT '',
    submitter_count          INTEGER NOT NULL DEFAULT 0,
    last_snapshot_id         INTEGER REFERENCES snapshots(snapshot_id)
);

-- VCV 분류 변경 이력 (diff)
CREATE TABLE IF NOT EXISTS variation_history (
    id                       INTEGER PRIMARY KEY,
    variation_id             INTEGER NOT NULL REFERENCES variants(variation_id),
    snapshot_id              INTEGER NOT NULL REFERENCES snapshots(snapshot_id),
    aggregate_classification TEXT    NOT NULL DEFAULT '',
    aggregate_review_status  TEXT    NOT NULL DEFAULT '',
    submitter_count          INTEGER NOT NULL DEFAULT 0,
    UNIQUE (variation_id, snapshot_id)
);

-- SCV 분류 변경 이력 (diff)
CREATE TABLE IF NOT EXISTS submission_history (
    id                   INTEGER PRIMARY KEY,
    scv_accession        TEXT    NOT NULL,
    variation_id         INTEGER NOT NULL REFERENCES variants(variation_id),
    submitter_id         TEXT    REFERENCES submitters(submitter_id),
    snapshot_id          INTEGER NOT NULL REFERENCES snapshots(snapshot_id),
    classification       TEXT    NOT NULL DEFAULT '',
    review_status        TEXT    NOT NULL DEFAULT '',
    date_last_evaluated  TEXT,
    condition            TEXT,
    origin               TEXT,
    UNIQUE (scv_accession, snapshot_id)
);

CREATE INDEX IF NOT EXISTS idx_variation_history_vid
    ON variation_history (variation_id);

CREATE INDEX IF NOT EXISTS idx_submission_history_scv
    ON submission_history (scv_accession);

CREATE INDEX IF NOT EXISTS idx_submission_history_vid
    ON submission_history (variation_id);
"""


def init_db(db_path: Path) -> sqlite3.Connection:
    """DB 파일을 열고 스키마를 초기화한다. 이미 존재하면 멱등하게 동작한다."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_DDL)
    return conn
