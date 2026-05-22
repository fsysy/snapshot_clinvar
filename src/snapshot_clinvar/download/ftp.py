from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from ftplib import FTP

logger = logging.getLogger(__name__)

_FTP_HOST = "ftp.ncbi.nlm.nih.gov"
_BASE_HTTPS = "https://ftp.ncbi.nlm.nih.gov"

# 현재 릴리즈 (2025+): /pub/clinvar/xml/
_DIR_CURRENT = "/pub/clinvar/xml"
# 구 VCV 아카이브 (2019-2024): /pub/clinvar/xml/VCV_xml_old_format/archive/YYYY/
_DIR_VCV_ARCHIVE = "/pub/clinvar/xml/VCV_xml_old_format/archive"
# 구 Full 아카이브 (2015-2018): /pub/clinvar/xml/RCV_xml_old_format/archive/YYYY/
_DIR_FULL_ARCHIVE = "/pub/clinvar/xml/RCV_xml_old_format/archive"

# ClinVarFullRelease_2017-01.xml.gz
_RE_FULL = re.compile(r"^ClinVarFullRelease_(\d{4}-\d{2})\.xml\.gz$")
# ClinVarVCVRelease_2025-01.xml.gz  또는  ClinVarVariationRelease_2024-01.xml.gz
_RE_VCV = re.compile(r"^ClinVar(?:VCV|Variation)Release_(\d{4}-\d{2})\.xml\.gz$")

_YEAR_RE = re.compile(r"^(\d{4})$")


@dataclass(slots=True)
class ReleaseInfo:
    snapshot_date: str   # 'YYYY-MM'
    filename: str        # 원본 파일명
    url: str             # HTTPS 다운로드 URL
    md5_url: str         # HTTPS MD5 URL
    parser_type: str     # 'full' | 'vcv'


# ---------------------------------------------------------------------------
# 공개 API
# ---------------------------------------------------------------------------

def list_releases(
    since: str = "2015",
    until: str | None = None,
    interval_months: int = 1,
) -> list[ReleaseInfo]:
    """NCBI FTP에서 ClinVar XML 릴리즈 목록을 조회한다.

    Args:
        since: 시작 연도 또는 'YYYY-MM'. 기본 '2015'.
        until: 종료 연도 또는 'YYYY-MM'. None이면 현재까지.
        interval_months: 샘플링 간격(개월). 12이면 연 1회.

    Returns:
        날짜 오름차순 ReleaseInfo 리스트.
    """
    since_ym = _to_ym(since, default_month="01")
    until_ym = _to_ym(until, default_month="12") if until else "9999-12"

    releases = _fetch_all(since_ym, until_ym)
    return _apply_interval(releases, interval_months)


# ---------------------------------------------------------------------------
# 내부 구현
# ---------------------------------------------------------------------------

def _fetch_all(since_ym: str, until_ym: str) -> list[ReleaseInfo]:
    """FTP에 접속해 조건에 맞는 릴리즈 목록을 반환한다."""
    since_year = int(since_ym[:4])
    until_year = int(until_ym[:4]) if until_ym != "9999-12" else 9999

    releases: list[ReleaseInfo] = []

    logger.info("FTP 접속: %s (since=%s, until=%s)", _FTP_HOST, since_ym, until_ym)
    with FTP(_FTP_HOST) as ftp:
        ftp.login()

        # 1) 현재 디렉토리 (2025+)
        logger.debug("현재 디렉토리 스캔: %s", _DIR_CURRENT)
        _collect_from_dir(ftp, _DIR_CURRENT, since_ym, until_ym, releases)

        # 2) VCV 아카이브 (2019-2024) — 연도 서브디렉토리
        logger.debug("VCV 아카이브 스캔: %s", _DIR_VCV_ARCHIVE)
        _collect_from_yearly_archive(ftp, _DIR_VCV_ARCHIVE, since_year, until_year,
                                     since_ym, until_ym, releases)

        # 3) Full 아카이브 (2015-2018) — 연도 서브디렉토리
        logger.debug("Full 아카이브 스캔: %s", _DIR_FULL_ARCHIVE)
        _collect_from_yearly_archive(ftp, _DIR_FULL_ARCHIVE, since_year, until_year,
                                     since_ym, until_ym, releases)

    # 날짜 중복 제거: 같은 날짜면 vcv 우선 (full보다 정보 풍부)
    seen: dict[str, ReleaseInfo] = {}
    for r in releases:
        if r.snapshot_date not in seen or r.parser_type == "vcv":
            seen[r.snapshot_date] = r

    result = sorted(seen.values(), key=lambda r: r.snapshot_date)
    logger.info("릴리즈 %d건 수집 완료", len(result))
    return result


def _collect_from_dir(
    ftp: FTP,
    directory: str,
    since_ym: str,
    until_ym: str,
    out: list[ReleaseInfo],
) -> None:
    """단일 디렉토리에서 릴리즈 파일을 수집한다."""
    try:
        entries = ftp.nlst(directory)
    except Exception:
        return
    for entry in entries:
        name = entry.rsplit("/", 1)[-1]
        m = _RE_FULL.match(name) or _RE_VCV.match(name)
        if not m:
            continue
        date = m.group(1)
        if not (since_ym <= date <= until_ym):
            continue
        parser_type = "full" if _RE_FULL.match(name) else "vcv"
        url = f"{_BASE_HTTPS}{directory}/{name}"
        out.append(ReleaseInfo(
            snapshot_date=date,
            filename=name,
            url=url,
            md5_url=f"{url}.md5",
            parser_type=parser_type,
        ))


def _collect_from_yearly_archive(
    ftp: FTP,
    archive_dir: str,
    since_year: int,
    until_year: int,
    since_ym: str,
    until_ym: str,
    out: list[ReleaseInfo],
) -> None:
    """연도 서브디렉토리 구조 아카이브에서 릴리즈를 수집한다."""
    try:
        year_entries = ftp.nlst(archive_dir)
    except Exception:
        return
    for ye in year_entries:
        year_name = ye.rsplit("/", 1)[-1]
        if not _YEAR_RE.match(year_name):
            continue
        year = int(year_name)
        if year < since_year or year > until_year:
            continue
        _collect_from_dir(ftp, f"{archive_dir}/{year_name}", since_ym, until_ym, out)


def _apply_interval(releases: list[ReleaseInfo], interval_months: int) -> list[ReleaseInfo]:
    """N개월 간격으로 첫 번째 릴리즈만 선택한다."""
    if interval_months <= 1:
        return releases

    result: list[ReleaseInfo] = []
    last_ym: str | None = None

    for r in releases:
        if last_ym is None or _ym_diff(last_ym, r.snapshot_date) >= interval_months:
            result.append(r)
            last_ym = r.snapshot_date

    return result


def _to_ym(value: str, default_month: str = "01") -> str:
    """'YYYY' → 'YYYY-MM', 'YYYY-MM' → 'YYYY-MM'."""
    if re.fullmatch(r"\d{4}", value):
        return f"{value}-{default_month}"
    if re.fullmatch(r"\d{4}-\d{2}", value):
        return value
    raise ValueError(f"날짜 형식 오류 (YYYY 또는 YYYY-MM 필요): {value!r}")


def _ym_diff(a: str, b: str) -> int:
    """'YYYY-MM' 두 날짜의 개월 차이 (b - a)."""
    ay, am = int(a[:4]), int(a[5:])
    by_, bm = int(b[:4]), int(b[5:])
    return (by_ - ay) * 12 + (bm - am)
