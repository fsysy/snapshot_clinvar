from __future__ import annotations

import hashlib
import pathlib
from unittest.mock import MagicMock, patch

import pytest

from snapshot_clinvar.download.ftp import (
    ReleaseInfo,
    _apply_interval,
    _fetch_all,
    _to_ym,
    _ym_diff,
    list_releases,
)
from snapshot_clinvar.download.fetcher import (
    _md5_of,
    _parse_md5_file,
    download_release,
)


# ---------------------------------------------------------------------------
# _to_ym
# ---------------------------------------------------------------------------

def test_to_ym_year_only():
    assert _to_ym("2015") == "2015-01"
    assert _to_ym("2015", default_month="12") == "2015-12"


def test_to_ym_year_month():
    assert _to_ym("2024-06") == "2024-06"


def test_to_ym_invalid():
    with pytest.raises(ValueError):
        _to_ym("24")
    with pytest.raises(ValueError):
        _to_ym("2024/01")


# ---------------------------------------------------------------------------
# _ym_diff
# ---------------------------------------------------------------------------

def test_ym_diff_same_month():
    assert _ym_diff("2024-01", "2024-01") == 0


def test_ym_diff_one_year():
    assert _ym_diff("2023-01", "2024-01") == 12


def test_ym_diff_cross_year():
    assert _ym_diff("2023-10", "2024-03") == 5


# ---------------------------------------------------------------------------
# _apply_interval
# ---------------------------------------------------------------------------

def _make_releases(dates: list[str]) -> list[ReleaseInfo]:
    return [
        ReleaseInfo(
            snapshot_date=d,
            filename=f"ClinVarVCVRelease_{d}.xml.gz",
            url=f"https://example.com/{d}.xml.gz",
            md5_url=f"https://example.com/{d}.xml.gz.md5",
            parser_type="vcv",
        )
        for d in dates
    ]


def test_apply_interval_1_returns_all():
    dates = ["2020-01", "2020-06", "2021-01"]
    releases = _make_releases(dates)
    assert _apply_interval(releases, 1) == releases


def test_apply_interval_12_picks_annually():
    # 매월 2015-01 ~ 2017-12 (36개)
    dates = []
    for y in range(2015, 2018):
        for m in range(1, 13):
            dates.append(f"{y}-{m:02d}")
    releases = _make_releases(dates)
    result = _apply_interval(releases, 12)
    assert len(result) == 3
    assert [r.snapshot_date for r in result] == ["2015-01", "2016-01", "2017-01"]


def test_apply_interval_6_picks_biannually():
    dates = [f"2020-{m:02d}" for m in range(1, 13)]
    releases = _make_releases(dates)
    result = _apply_interval(releases, 6)
    assert len(result) == 2
    assert result[0].snapshot_date == "2020-01"
    assert result[1].snapshot_date == "2020-07"


def test_apply_interval_empty_input():
    assert _apply_interval([], 12) == []


# ---------------------------------------------------------------------------
# _fetch_all — FTP 모킹
# ---------------------------------------------------------------------------

_FTP_FILENAMES = [
    "/pub/clinvar/xml/ClinVarFullRelease_2016-01.xml.gz",
    "/pub/clinvar/xml/ClinVarFullRelease_2017-01.xml.gz",
    "/pub/clinvar/xml/ClinVarVCVRelease_2020-01.xml.gz",
    "/pub/clinvar/xml/ClinVarVCVRelease_2020-01.xml.gz.md5",   # MD5 파일 — 필터되어야 함
    "/pub/clinvar/xml/ClinVarVCVRelease_2024-01.xml.gz",
    "/pub/clinvar/xml/variant_summary.txt.gz",                  # 비관련 파일 — 필터
]


def _mock_ftp_context(filenames):
    """FTP context manager를 모킹한다."""
    mock_ftp = MagicMock()
    mock_ftp.nlst.return_value = filenames
    mock_ftp.__enter__ = MagicMock(return_value=mock_ftp)
    mock_ftp.__exit__ = MagicMock(return_value=False)
    return mock_ftp


@patch("snapshot_clinvar.download.ftp.FTP")
def test_fetch_all_filters_non_xml(mock_ftp_cls):
    mock_ftp_cls.return_value = _mock_ftp_context(_FTP_FILENAMES)
    results = _fetch_all("2015-01", "9999-12")
    filenames = [r.filename for r in results]
    assert "variant_summary.txt.gz" not in filenames
    assert "ClinVarVCVRelease_2020-01.xml.gz.md5" not in filenames


@patch("snapshot_clinvar.download.ftp.FTP")
def test_fetch_all_detects_parser_type(mock_ftp_cls):
    mock_ftp_cls.return_value = _mock_ftp_context(_FTP_FILENAMES)
    results = _fetch_all("2015-01", "9999-12")
    by_date = {r.snapshot_date: r for r in results}
    assert by_date["2016-01"].parser_type == "full"
    assert by_date["2020-01"].parser_type == "vcv"


@patch("snapshot_clinvar.download.ftp.FTP")
def test_fetch_all_since_filter(mock_ftp_cls):
    mock_ftp_cls.return_value = _mock_ftp_context(_FTP_FILENAMES)
    results = _fetch_all("2020-01", "9999-12")
    dates = [r.snapshot_date for r in results]
    assert "2016-01" not in dates
    assert "2020-01" in dates


@patch("snapshot_clinvar.download.ftp.FTP")
def test_fetch_all_until_filter(mock_ftp_cls):
    mock_ftp_cls.return_value = _mock_ftp_context(_FTP_FILENAMES)
    results = _fetch_all("2015-01", "2017-12")
    dates = [r.snapshot_date for r in results]
    assert "2020-01" not in dates
    assert "2016-01" in dates


@patch("snapshot_clinvar.download.ftp.FTP")
def test_fetch_all_sorted(mock_ftp_cls):
    mock_ftp_cls.return_value = _mock_ftp_context(_FTP_FILENAMES)
    results = _fetch_all("2015-01", "9999-12")
    dates = [r.snapshot_date for r in results]
    assert dates == sorted(dates)


@patch("snapshot_clinvar.download.ftp.FTP")
def test_fetch_all_url_format(mock_ftp_cls):
    mock_ftp_cls.return_value = _mock_ftp_context(_FTP_FILENAMES)
    results = _fetch_all("2015-01", "9999-12")
    r = next(r for r in results if r.snapshot_date == "2020-01")
    assert r.url == "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/xml/ClinVarVCVRelease_2020-01.xml.gz"
    assert r.md5_url == r.url + ".md5"


@patch("snapshot_clinvar.download.ftp.FTP")
def test_list_releases_interval_12(mock_ftp_cls):
    # 2016, 2017, 2020, 2024 → interval 12m → 모두 선택 (각 연도 첫 번째)
    mock_ftp_cls.return_value = _mock_ftp_context(_FTP_FILENAMES)
    results = list_releases(since="2015", interval_months=12)
    assert len(results) == 4


# ---------------------------------------------------------------------------
# _md5_of
# ---------------------------------------------------------------------------

def test_md5_of(tmp_path):
    content = b"hello clinvar"
    p = tmp_path / "file.bin"
    p.write_bytes(content)
    expected = hashlib.md5(content).hexdigest()
    assert _md5_of(p) == expected


# ---------------------------------------------------------------------------
# _parse_md5_file
# ---------------------------------------------------------------------------

def test_parse_md5_file_with_filename(tmp_path):
    p = tmp_path / "file.md5"
    digest = "abc123def456" + "0" * 20
    p.write_text(f"{digest}  ClinVarVCVRelease_2024-01.xml.gz\n")
    assert _parse_md5_file(p) == digest


def test_parse_md5_file_hex_only(tmp_path):
    p = tmp_path / "file.md5"
    digest = "abc123def456" + "0" * 20
    p.write_text(digest + "\n")
    assert _parse_md5_file(p) == digest


# ---------------------------------------------------------------------------
# download_release — subprocess 모킹
# ---------------------------------------------------------------------------

def _make_release(tmp_path: pathlib.Path) -> ReleaseInfo:
    return ReleaseInfo(
        snapshot_date="2024-01",
        filename="ClinVarVCVRelease_2024-01.xml.gz",
        url="https://ftp.ncbi.nlm.nih.gov/pub/clinvar/xml/ClinVarVCVRelease_2024-01.xml.gz",
        md5_url="https://ftp.ncbi.nlm.nih.gov/pub/clinvar/xml/ClinVarVCVRelease_2024-01.xml.gz.md5",
        parser_type="vcv",
    )


@patch("snapshot_clinvar.download.fetcher.subprocess.run")
def test_download_release_calls_wget(mock_run, tmp_path):
    release = _make_release(tmp_path)
    content = b"fake xml content"
    dest_path = tmp_path / release.filename
    md5_path = tmp_path / (release.filename + ".md5")

    def fake_wget(cmd, timeout):
        # wget 호출마다 파일을 만들어준다
        output = pathlib.Path(cmd[cmd.index("-O") + 1])
        if str(output).endswith(".md5"):
            digest = hashlib.md5(content).hexdigest()
            output.write_text(f"{digest}  {release.filename}\n")
        else:
            output.write_bytes(content)
        return MagicMock(returncode=0)

    mock_run.side_effect = fake_wget

    result = download_release(release, tmp_path, verify_md5=True)
    assert result == dest_path
    assert dest_path.exists()
    assert mock_run.call_count == 2   # XML + .md5


@patch("snapshot_clinvar.download.fetcher.subprocess.run")
def test_download_release_md5_mismatch_raises(mock_run, tmp_path):
    release = _make_release(tmp_path)
    content = b"fake xml content"

    def fake_wget(cmd, timeout):
        output = pathlib.Path(cmd[cmd.index("-O") + 1])
        if str(output).endswith(".md5"):
            output.write_text("0000000000000000000000000000000000000  file\n")
        else:
            output.write_bytes(content)
        return MagicMock(returncode=0)

    mock_run.side_effect = fake_wget

    with pytest.raises(RuntimeError, match="MD5 불일치"):
        download_release(release, tmp_path, verify_md5=True)


@patch("snapshot_clinvar.download.fetcher.subprocess.run")
def test_download_release_wget_failure_raises(mock_run, tmp_path):
    release = _make_release(tmp_path)
    mock_run.return_value = MagicMock(returncode=1)

    with pytest.raises(RuntimeError, match="wget 실패"):
        download_release(release, tmp_path, verify_md5=False)


@patch("snapshot_clinvar.download.fetcher.subprocess.run")
def test_download_release_creates_dest_dir(mock_run, tmp_path):
    release = _make_release(tmp_path)
    dest_dir = tmp_path / "new" / "subdir"
    content = b"data"

    def fake_wget(cmd, timeout):
        output = pathlib.Path(cmd[cmd.index("-O") + 1])
        output.write_bytes(content)
        return MagicMock(returncode=0)

    mock_run.side_effect = fake_wget

    download_release(release, dest_dir, verify_md5=False)
    assert dest_dir.exists()
