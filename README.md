# snapshot_clinvar

NCBI ClinVar의 월별 릴리즈 XML을 다운로드하고, 변이별 **임상 분류(classification)와 review status가 시간에 따라 어떻게 변해왔는지** 추적·분석하는 도구입니다.

- **VCV(aggregate)** 분류 변경 이력 추적
- **SCV(submitter별)** 분류 변경 이력 추적
- CLI로 다운로드·적재·조회, 웹 대시보드로 시각화

---

## 설치

```bash
# uv 필요 (https://docs.astral.sh/uv/)
git clone <repo-url>
cd snapshot_clinvar
uv sync
```

---

## 빠른 시작

```bash
# 1. 연 1회 간격 스냅샷 다운로드 (2015~현재, 약 12개 파일)
uv run clinvar-tracker download --since 2015 --interval 12m

# 2. DB 적재
uv run clinvar-tracker ingest

# 3. 변이 조회
uv run clinvar-tracker query BRCA1          # 유전자명 (미지원, query는 VariationID 사용)
uv run clinvar-tracker query 17070          # VariationID
uv run clinvar-tracker query VCV000017070   # VCV accession

# 4. 웹 대시보드
uv run clinvar-tracker serve
# → http://127.0.0.1:8050/
```

---

## CLI 명령어

### `download` — 스냅샷 다운로드

```bash
uv run clinvar-tracker download [OPTIONS]
```

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--since` | `2015` | 시작 연도 또는 `YYYY-MM` |
| `--until` | 현재까지 | 종료 연도 또는 `YYYY-MM` |
| `--interval` | `12m` | 샘플링 간격 (`12m` / `6m` / `3m` / `1m`) |
| `--dest` | `data/raw/` | 저장 디렉토리 |
| `--dry-run` | — | 목록만 출력, 다운로드 안 함 |
| `--no-verify` | — | MD5 검증 생략 |

```bash
# 먼저 목록 확인
uv run clinvar-tracker download --since 2015 --interval 12m --dry-run

# 실제 다운로드 + 로그 파일 기록
uv run clinvar-tracker --log-file data/download.log download --since 2015 --interval 12m
```

### `ingest` — DB 적재

```bash
uv run clinvar-tracker ingest [OPTIONS]
```

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--snapshot` | 전체 | 특정 날짜만 적재 (`YYYY-MM`) |
| `--db` | `data/clinvar_tracker.db` | SQLite DB 경로 |
| `--raw-dir` | `data/raw/` | XML.gz 디렉토리 |
| `--force` | — | 이미 적재된 스냅샷 재처리 |

### `query` — 터미널 이력 조회

```bash
uv run clinvar-tracker query <VARIATION_ID|VCV_ACCESSION> [--scv SCV_ACCESSION]
```

```
[변이 정보]
  VariationID  : 17070
  VCV          : VCV000017070
  Gene         : BRCA1
  분류          : Pathogenic
  ...

[VCV 분류 변경 이력]  (3건)
날짜        classification                             review_status
----------------------------------------------------------------------
2015-01     Pathogenic                                 no assertion criteria provided
2020-01     Pathogenic                                 criteria provided, multiple submitters
...
```

### `serve` — 웹 대시보드

```bash
uv run clinvar-tracker serve [--host 127.0.0.1] [--port 8050]
```

대시보드에서 유전자명 / VCV accession / VariationID / HGVS 키워드로 검색 후 행을 클릭하면 분류 변경 이력 차트와 SCV 이력 테이블을 확인할 수 있습니다.

### 전역 옵션 (모든 명령 공통)

```bash
uv run clinvar-tracker --log-file data/run.log --log-level DEBUG <command>
```

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--log-file` | 없음 | 로그 파일 경로 (미지정 시 파일 로그 없음) |
| `--log-level` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |

---

## 데이터 소스

NCBI FTP에서 세 가지 디렉토리를 탐색합니다.

| 기간 | 디렉토리 | 파일명 |
|---|---|---|
| 2015–2024 | `.../RCV_xml_old_format/archive/YYYY/` | `ClinVarFullRelease_YYYY-MM.xml.gz` |
| 2019–2024 | `.../VCV_xml_old_format/archive/YYYY/` | `ClinVarVariationRelease_YYYY-MM.xml.gz` |
| 2025+ | `.../xml/` | `ClinVarVCVRelease_YYYY-MM.xml.gz` |

같은 날짜에 Full과 VCV 포맷이 모두 존재하면 VCV를 우선 사용합니다.

---

## 프로젝트 구조

```
snapshot_clinvar/
├── pyproject.toml
├── src/snapshot_clinvar/
│   ├── cli.py               # Click 진입점
│   ├── download/
│   │   ├── ftp.py           # FTP 릴리즈 목록 탐색
│   │   └── fetcher.py       # wget 다운로드 + MD5 검증
│   ├── parse/
│   │   ├── base.py          # 공통 dataclass
│   │   ├── full_release.py  # ClinVarFullRelease 파서 (2015~2018)
│   │   └── vcv_release.py   # ClinVarVCVRelease 파서 (2019~)
│   ├── db/
│   │   ├── schema.py        # SQLite 스키마 초기화
│   │   ├── ingest.py        # diff 기반 적재
│   │   └── query.py         # 이력 조회 함수
│   └── web/
│       └── app.py           # Plotly-Dash 대시보드
├── tests/                   # pytest (109개)
└── data/                    # gitignore — XML.gz, DB, 로그
    ├── raw/                 # 다운로드된 XML.gz
    └── clinvar_tracker.db
```

---

## DB 스키마

```
variants            — VCV 최신 상태 (variation_id, vcv_accession, gene, hgvs, 좌표, 분류)
submitters          — submitter 메타데이터
snapshots           — 처리된 스냅샷 인벤토리
variation_history   — VCV 분류 변경 diff 이력
submission_history  — SCV 분류 변경 diff 이력
```

**Diff 기준:** `classification` 또는 `review_status`가 이전 스냅샷 대비 변화할 때만 기록합니다. `date_last_evaluated` 변화는 트리거 조건에서 제외합니다.

---

## 개발

```bash
# 테스트
uv run python -m pytest

# 린트
uv run ruff check src/ tests/
uv run ruff format src/ tests/
```

> **주의:** `uv run pytest` 는 시스템 PATH의 pytest를 잡을 수 있습니다. `uv run python -m pytest` 를 사용하세요.

---

## 의존성

| 패키지 | 용도 |
|---|---|
| `click` | CLI |
| `plotly` + `dash` | 웹 대시보드 |
| `tqdm` | 진행률 표시 (파서 내부) |
| `wget` (시스템) | 다운로드 (resume 지원) |

표준 라이브러리만으로 처리: `ftplib`, `sqlite3`, `xml.etree.ElementTree`, `hashlib`, `logging`
