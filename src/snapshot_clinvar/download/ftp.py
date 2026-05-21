from __future__ import annotations

import re
from dataclasses import dataclass
from ftplib import FTP

_FTP_HOST = "ftp.ncbi.nlm.nih.gov"
_FTP_DIR = "/pub/clinvar/xml"
_BASE_HTTPS = "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/xml"

# ClinVarFullRelease_2017-01.xml.gz
_RE_FULL = re.compile(r"^ClinVarFullRelease_(\d{4}-\d{2})\.xml\.gz$")
# ClinVarVCVRelease_2024-01.xml.gz  또는  ClinVarVariationRelease_2024-01.xml.gz
_RE_VCV = re.compile(r"^ClinVar(?:VCV|Variation)Release_(\d{4}-\d{2})\.xml\.gz$")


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
    with FTP(_FTP_HOST) as ftp:
        ftp.login()
        entries = ftp.nlst(_FTP_DIR)

    releases: list[ReleaseInfo] = []
    for entry in entries:
        name = entry.rsplit("/", 1)[-1]   # FTP가 전체 경로를 돌려줄 수도 있음
        m = _RE_FULL.match(name) or _RE_VCV.match(name)
        if not m:
            continue
        date = m.group(1)
        if not (since_ym <= date <= until_ym):
            continue
        parser_type = "full" if _RE_FULL.match(name) else "vcv"
        url = f"{_BASE_HTTPS}/{name}"
        releases.append(ReleaseInfo(
            snapshot_date=date,
            filename=name,
            url=url,
            md5_url=f"{url}.md5",
            parser_type=parser_type,
        ))

    releases.sort(key=lambda r: r.snapshot_date)
    return releases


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
