from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from .ftp import ReleaseInfo


def download_release(
    release: ReleaseInfo,
    dest_dir: Path,
    *,
    verify_md5: bool = True,
    show_progress: bool = True,
) -> Path:
    """ReleaseInfo 1건을 다운로드하고 MD5를 검증한다.

    Args:
        release: ftp.list_releases()로 얻은 릴리즈 정보.
        dest_dir: 저장 디렉토리. 없으면 생성한다.
        verify_md5: True이면 .md5 파일을 내려받아 체크섬 검증.
        show_progress: False이면 wget 출력 억제.

    Returns:
        다운로드된 XML.gz 파일 경로.

    Raises:
        RuntimeError: wget 실패 또는 MD5 불일치 시.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / release.filename

    _wget(release.url, dest_path, show_progress=show_progress)

    if verify_md5:
        md5_path = dest_dir / (release.filename + ".md5")
        _wget(release.md5_url, md5_path, show_progress=False)
        expected = _parse_md5_file(md5_path)
        actual = _md5_of(dest_path)
        if actual != expected:
            raise RuntimeError(
                f"MD5 불일치: {release.filename}\n"
                f"  expected: {expected}\n"
                f"  actual:   {actual}"
            )

    return dest_path


# ---------------------------------------------------------------------------
# 내부 헬퍼
# ---------------------------------------------------------------------------

def _wget(url: str, dest: Path, *, show_progress: bool = True) -> None:
    """wget -c 로 파일을 다운로드한다 (resume 지원)."""
    cmd = ["wget", "-c", "-O", str(dest), url]
    if not show_progress:
        cmd.insert(1, "-q")
    result = subprocess.run(cmd, timeout=7200)
    if result.returncode != 0:
        raise RuntimeError(f"wget 실패 (exit={result.returncode}): {url}")


def _md5_of(path: Path) -> str:
    """파일의 MD5 hex digest를 반환한다 (1 MiB 청크 스트리밍)."""
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_md5_file(md5_path: Path) -> str:
    """NCBI .md5 파일에서 hex digest를 파싱한다.

    형식: '<hex>  <filename>' 또는 '<hex>'
    """
    return md5_path.read_text().strip().split()[0]
