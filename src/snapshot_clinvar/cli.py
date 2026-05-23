from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

import click

logger = logging.getLogger(__name__)

_DEFAULT_DB = Path("data/clinvar_tracker.db")
_DEFAULT_RAW = Path("data/raw")


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------

def _parse_interval(value: str) -> int:
    """'12m' → 12, '6m' → 6"""
    v = value.strip().lower()
    if v.endswith("m") and v[:-1].isdigit():
        n = int(v[:-1])
        if n >= 1:
            return n
    raise click.BadParameter(f"형식 오류 (예: 12m, 6m, 3m, 1m): {value!r}")


def _open_db(db_path: Path):
    from snapshot_clinvar.db.schema import init_db
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return init_db(db_path)


def _get_parser(path: Path):
    from snapshot_clinvar.parse.full_release import FullReleaseParser
    from snapshot_clinvar.parse.vcv_release import VCVReleaseParser
    if FullReleaseParser.can_handle(path):
        return FullReleaseParser(path)
    if VCVReleaseParser.can_handle(path):
        return VCVReleaseParser(path)
    return None


def _date_from_filename(name: str) -> str | None:
    m = re.search(r"(\d{4}-\d{2})", name)
    return m.group(1) if m else None


def _setup_logging(log_file: str | None, log_level: str) -> None:
    """패키지 루트 로거를 설정한다.

    - log_file 지정 시: 파일에 INFO 이상 타임스탬프 포함 기록
    - 콘솔 출력은 click.echo가 담당 (로거 콘솔 핸들러 없음)
    """
    level = getattr(logging, log_level.upper(), logging.INFO)
    pkg = logging.getLogger("snapshot_clinvar")
    pkg.setLevel(level)

    if not log_file:
        return

    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(level)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))
    pkg.addHandler(fh)


# ---------------------------------------------------------------------------
# CLI 그룹
# ---------------------------------------------------------------------------

@click.group()
@click.option("--log-file", default=None, metavar="PATH",
              help="로그 파일 경로 (미지정 시 파일 로그 없음)")
@click.option("--log-level", default="INFO", show_default=True,
              type=click.Choice(["DEBUG", "INFO", "WARNING", "ERROR"], case_sensitive=False),
              help="로그 레벨")
def main(log_file, log_level):
    """ClinVar 변이 임상 분류 시간 추이 추적 도구."""
    _setup_logging(log_file, log_level)


# ---------------------------------------------------------------------------
# download
# ---------------------------------------------------------------------------

@main.command()
@click.option("--since", default="2015", show_default=True,
              help="시작 연도 또는 YYYY-MM")
@click.option("--until", default=None,
              help="종료 연도 또는 YYYY-MM (기본: 현재까지)")
@click.option("--interval", "interval_str", default="12m", show_default=True,
              help="샘플링 간격 (예: 12m, 6m, 3m, 1m)")
@click.option("--dest", "dest_dir", default=str(_DEFAULT_RAW), show_default=True,
              type=click.Path(), help="저장 디렉토리")
@click.option("--dry-run", is_flag=True,
              help="목록만 출력하고 다운로드하지 않음")
@click.option("--no-verify", is_flag=True,
              help="MD5 검증 생략")
def download(since, until, interval_str, dest_dir, dry_run, no_verify):
    """NCBI FTP에서 ClinVar XML 스냅샷을 다운로드한다."""
    from snapshot_clinvar.download.ftp import list_releases
    from snapshot_clinvar.download.fetcher import download_release

    interval_months = _parse_interval(interval_str)
    dest = Path(dest_dir)

    logger.info("download 시작: since=%s, until=%s, interval=%s, dest=%s",
                since, until, interval_str, dest_dir)
    click.echo(f"릴리즈 목록 조회 중... (since={since}"
               + (f", until={until}" if until else "") + f", interval={interval_str})")
    releases = list_releases(since=since, until=until, interval_months=interval_months)

    if not releases:
        click.echo("해당 조건의 릴리즈가 없습니다.")
        logger.warning("릴리즈 없음: since=%s, until=%s", since, until)
        return

    click.echo(f"총 {len(releases)}개 릴리즈 발견:")
    for r in releases:
        status = "[존재]" if (dest / r.filename).exists() else "      "
        click.echo(f"  {status} {r.snapshot_date}  {r.filename}  [{r.parser_type}]")

    if dry_run:
        logger.info("dry-run 종료: %d건 나열", len(releases))
        return

    ok = skip = err = 0
    for r in releases:
        dest_path = dest / r.filename
        if dest_path.exists():
            click.echo(f"[SKIP] {r.filename} — 이미 존재")
            logger.info("SKIP %s — 이미 존재", r.filename)
            skip += 1
            continue
        click.echo(f"[DOWN] {r.filename}")
        try:
            download_release(r, dest, verify_md5=not no_verify, show_progress=True)
            ok += 1
        except RuntimeError as e:
            click.echo(f"[ERR]  {e}", err=True)
            logger.error("다운로드 실패: %s — %s", r.filename, e)
            err += 1

    click.echo("완료.")
    logger.info("download 완료: ok=%d, skip=%d, err=%d", ok, skip, err)


# ---------------------------------------------------------------------------
# ingest
# ---------------------------------------------------------------------------

@main.command()
@click.option("--snapshot", "snapshot_date", default=None,
              help="적재할 스냅샷 날짜 YYYY-MM. 미지정 시 raw-dir 전체")
@click.option("--db", "db_path", default=str(_DEFAULT_DB), show_default=True,
              type=click.Path(), help="SQLite DB 경로")
@click.option("--raw-dir", default=str(_DEFAULT_RAW), show_default=True,
              type=click.Path(), help="XML.gz 파일 디렉토리")
@click.option("--force", is_flag=True,
              help="이미 적재된 스냅샷도 재처리")
def ingest(snapshot_date, db_path, raw_dir, force):
    """ClinVar XML.gz 파일을 파싱해 DB에 diff 방식으로 적재한다."""
    from snapshot_clinvar.db.ingest import ingest_snapshot, register_snapshot
    from snapshot_clinvar.db.query import list_snapshots

    db = _open_db(Path(db_path))
    raw = Path(raw_dir)

    if snapshot_date:
        files = sorted(raw.glob(f"*{snapshot_date}*.xml.gz"),
                       key=lambda p: _date_from_filename(p.name) or "")
    else:
        files = sorted(raw.glob("*.xml.gz"),
                       key=lambda p: _date_from_filename(p.name) or "")

    if not files:
        click.echo("적재할 파일이 없습니다.", err=True)
        logger.error("적재할 파일 없음: raw_dir=%s, snapshot=%s", raw_dir, snapshot_date)
        sys.exit(1)

    already_done = {s["snapshot_date"] for s in list_snapshots(db)}
    logger.info("ingest 시작: 대상 %d개 파일", len(files))

    for file_path in files:
        date = _date_from_filename(file_path.name)
        if date is None:
            click.echo(f"[SKIP] 날짜 추출 실패: {file_path.name}", err=True)
            logger.warning("날짜 추출 실패: %s", file_path.name)
            continue

        if date in already_done and not force:
            click.echo(f"[SKIP] {file_path.name} — 이미 적재됨 (--force 로 재처리)")
            logger.info("SKIP %s — 이미 적재됨", file_path.name)
            continue

        parser = _get_parser(file_path)
        if parser is None:
            click.echo(f"[SKIP] 지원하지 않는 파일: {file_path.name}", err=True)
            logger.warning("지원하지 않는 파일: %s", file_path.name)
            continue

        click.echo(f"[INGEST] {file_path.name} ...", nl=False)
        logger.info("INGEST 시작: %s", file_path.name)
        sid = register_snapshot(db, date, file_path)
        stats = ingest_snapshot(db, parser.parse(), sid)
        click.echo(
            f"  완료 — variants={stats['variants_upserted']:,}, "
            f"vcv_diffs={stats['vcv_diffs']:,}, scv_diffs={stats['scv_diffs']:,}"
        )
        logger.info(
            "INGEST 완료: %s — variants=%d, vcv_diffs=%d, scv_diffs=%d",
            file_path.name, stats["variants_upserted"], stats["vcv_diffs"], stats["scv_diffs"],
        )

    db.close()
    logger.info("ingest 종료")


# ---------------------------------------------------------------------------
# analyze
# ---------------------------------------------------------------------------

@main.command()
@click.option("--db", "db_path", default=str(_DEFAULT_DB), show_default=True,
              type=click.Path(), help="SQLite DB 경로")
@click.option("--since", default="2019", show_default=True,
              help="코호트 시작 연도 (left-truncation 제거)")
@click.option("--min-variants", default=10, show_default=True,
              help="유전자별 최소 변이 수 (미만 시 유전자별 결과 제외)")
@click.option("--out", default=None, metavar="PATH",
              help="결과 저장 경로")
@click.option("--format", "fmt", default="table", show_default=True,
              type=click.Choice(["table", "json", "csv"]),
              help="출력 형식")
def analyze(db_path, since, min_variants, out, fmt):
    """VUS 재분류 패턴을 분석해 재평가 권고 주기를 산출한다."""
    from snapshot_clinvar.analyze.cohort import build_vus_cohort
    from snapshot_clinvar.analyze.survival import (
        compute_overall, compute_by_direction, compute_gene_breakdown,
    )
    from snapshot_clinvar.analyze.report import format_table, format_json, write_csv

    db = _open_db(Path(db_path))
    click.echo(f"VUS 코호트 추출 중... (since={since})")
    logger.info("analyze 시작: since=%s, min_variants=%d", since, min_variants)

    cohort = build_vus_cohort(db, since_year=since)
    click.echo(f"  → {len(cohort):,}개 변이 추출")
    logger.info("cohort 추출 완료: %d건", len(cohort))

    overall = compute_overall(cohort)
    by_direction = compute_by_direction(cohort)
    gene_df = compute_gene_breakdown(cohort, min_variants=min_variants)

    if fmt == "table":
        result = format_table(overall, by_direction, gene_df, cohort_since=since)
        click.echo(result)
        if out:
            Path(out).write_text(result, encoding="utf-8")
            click.echo(f"저장 완료: {out}")
    elif fmt == "json":
        result = format_json(overall, by_direction, gene_df, cohort_since=since)
        click.echo(result)
        if out:
            Path(out).write_text(result, encoding="utf-8")
            click.echo(f"저장 완료: {out}")
    elif fmt == "csv":
        if out:
            write_csv(gene_df, Path(out))
            click.echo(f"저장 완료: {out}")
        else:
            click.echo(gene_df.to_csv(index=False))

    db.close()
    logger.info("analyze 완료")


# ---------------------------------------------------------------------------
# query
# ---------------------------------------------------------------------------

@main.command()
@click.argument("variation_id")
@click.option("--db", "db_path", default=str(_DEFAULT_DB), show_default=True,
              type=click.Path(), help="SQLite DB 경로")
@click.option("--scv", "scv_accession", default=None,
              help="SCV accession 단위로 이력 조회")
def query(variation_id, db_path, scv_accession):
    """변이의 분류 변경 이력을 조회한다.

    \b
    VARIATION_ID: VariationID(숫자) 또는 VCV accession(VCV000123456)
    """
    from snapshot_clinvar.db.query import (
        get_variant,
        get_vcv_history,
        get_scv_history,
        get_scv_history_by_accession,
        search_variants,
    )

    db = _open_db(Path(db_path))

    # VCV accession → VariationID 변환
    if variation_id.upper().startswith("VCV"):
        results = search_variants(db, vcv_accession=variation_id.upper())
        if not results:
            click.echo(f"변이를 찾을 수 없습니다: {variation_id}", err=True)
            sys.exit(1)
        vid = results[0].variation_id
    else:
        try:
            vid = int(variation_id)
        except ValueError:
            click.echo(f"잘못된 VariationID: {variation_id!r}", err=True)
            sys.exit(1)

    # SCV 단위 이력
    if scv_accession:
        rows = get_scv_history_by_accession(db, scv_accession)
        if not rows:
            click.echo(f"이력 없음: {scv_accession}", err=True)
            sys.exit(1)
        _print_scv_table(f"SCV 이력 — {scv_accession}", rows)
        db.close()
        return

    # 변이 메타데이터
    variant = get_variant(db, vid)
    if variant is None:
        click.echo(f"변이를 찾을 수 없습니다: {vid}", err=True)
        sys.exit(1)

    click.echo(f"\n[변이 정보]")
    click.echo(f"  VariationID  : {variant.variation_id}")
    click.echo(f"  VCV          : {variant.vcv_accession}")
    click.echo(f"  Gene         : {variant.gene_symbol or '-'}")
    click.echo(f"  HGVS         : {variant.hgvs or '-'}")
    loc = f"{variant.chrom_grch38}:{variant.pos_grch38}" if variant.chrom_grch38 else "-"
    allele = f"{variant.ref}>{variant.alt}" if variant.ref else ""
    click.echo(f"  GRCh38       : {loc} {allele}".rstrip())
    click.echo(f"  분류          : {variant.aggregate_classification}")
    click.echo(f"  Review status: {variant.aggregate_review_status}")
    click.echo(f"  Submitters   : {variant.submitter_count}")

    vcv_hist = get_vcv_history(db, vid)
    if vcv_hist:
        click.echo(f"\n[VCV 분류 변경 이력]  ({len(vcv_hist)}건)")
        click.echo(f"{'날짜':<10}  {'classification':<42}  review_status")
        click.echo("-" * 110)
        for h in vcv_hist:
            click.echo(f"{h.snapshot_date:<10}  {h.aggregate_classification:<42}  {h.aggregate_review_status}")

    scv_hist = get_scv_history(db, vid)
    if scv_hist:
        _print_scv_table(f"SCV 분류 변경 이력  ({len(scv_hist)}건)", scv_hist)

    db.close()


def _print_scv_table(title, rows) -> None:
    click.echo(f"\n[{title}]")
    click.echo(f"{'날짜':<10}  {'SCV':<15}  {'classification':<35}  submitter")
    click.echo("-" * 110)
    for h in rows:
        click.echo(
            f"{h.snapshot_date:<10}  {h.scv_accession:<15}  "
            f"{h.classification:<35}  {h.submitter_name or '-'}"
        )


# ---------------------------------------------------------------------------
# serve
# ---------------------------------------------------------------------------

@main.command()
@click.option("--db", "db_path", default=str(_DEFAULT_DB), show_default=True,
              type=click.Path(), help="SQLite DB 경로")
@click.option("--port", default=8050, show_default=True, help="포트 번호")
@click.option("--host", default="127.0.0.1", show_default=True, help="바인드 호스트")
def serve(db_path, port, host):
    """Plotly-Dash 웹 대시보드를 실행한다."""
    try:
        from snapshot_clinvar.web.app import create_app
    except ImportError as e:
        click.echo(f"웹 대시보드 모듈을 불러올 수 없습니다: {e}", err=True)
        sys.exit(1)

    db = _open_db(Path(db_path))
    app = create_app(db)
    click.echo(f"대시보드 실행 중: http://{host}:{port}/")
    app.run(host=host, port=port, debug=False)
