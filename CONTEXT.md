# snapshot_clinvar — 프로젝트 컨텍스트

## 목적

NCBI ClinVar의 archived(과거 릴리즈) 데이터를 날짜 단위로 다운로드하고,
각 변이의 **임상적 분류(classification)와 review status가 시간에 따라 어떻게 변해왔는지** 추적·분석하는 시스템.

- 개별 submitter(SCV)가 보고한 분류 변화 추적
- Aggregate(VCV) 분류·review status 변화 추적
- 분류 변경 빈도·패턴 통계 산출

---

## 핵심 설계 결정 (확정)

| 결정 항목 | 선택 | 근거 |
|---|---|---|
| Primary 데이터 소스 | `ClinVarVCVRelease_YYYY-MM.xml.gz` (XML) | VCF에는 SCV(submitter별) 레코드 없음 → ADR-001 |
| 변이 Primary 식별자 | VariationID (VCV 번호) | genome build 변경에도 안정적, NCBI 영구 부여 |
| Submitter 레코드 식별자 | SCV accession | 제출 단위의 stable ID |
| Genome Build | GRCh38 전용 | 좌표는 조회 보조용, 분류 추적이 주목적 |
| 스냅샷 범위 | 2015년 ~ 현재 | 구 포맷(ClinVarFullRelease) + 신 포맷(VCVRelease) 혼용 |
| XML 파서 구조 | 어댑터 패턴 | 포맷별 Parser 클래스 + 공통 BaseParser 인터페이스 → ADR-002 |
| DB 저장 전략 | Diff 저장, 전체 변이 대상 | classification 또는 review_status 변화 시점만 기록 → ADR-003 |
| Diff 트리거 조건 | classification 또는 review_status 변화 | date_last_evaluated는 컬럼으로 저장하되 트리거 조건 제외 |
| 사용자 인터페이스 | CLI(Click) + 웹 대시보드(Plotly-Dash) | CLI: 다운로드·파싱·DB 적재 / Dash: 변이 검색 + 시간 추이 시각화 |
| 다운로드 실행 방식 | 수동 트리거 | `uv run clinvar-tracker download --since 2015 --interval 12m` |
| 패키지 관리 | uv + hatchling | pyproject.toml 필수 |
| DB 엔진 | SQLite (기본) | diff 방식으로 ~20-30M rows 수준, 필요 시 PostgreSQL 전환 |
| 테스트 | pytest | 파서·DB·쿼리 단위 테스트로 정합성 유지 |

---

## 도메인 용어

| 용어 | 정의 |
|---|---|
| **Snapshot** | 특정 날짜의 ClinVar 전체 릴리즈 XML 파일 1개 |
| **VCV (VariationArchive)** | NCBI가 하나의 변이에 부여하는 aggregate 레코드. VariationID로 식별 |
| **SCV (ClinicalAssertion)** | 개별 submitter가 제출한 분류 레코드. SCV accession으로 식별 |
| **Aggregate classification** | 여러 SCV를 종합한 VCV 레벨의 최종 분류 (Pathogenic, VUS, Benign 등) |
| **Review status** | 분류의 신뢰도 등급 (expert panel / criteria provided 등). VCV·SCV 각각 보유 |
| **Classification event** | classification 또는 review_status가 이전 스냅샷 대비 달라진 시점 |
| **Diff** | 연속된 두 스냅샷 간 변화가 감지된 VCV 또는 SCV 레코드 |
| **Interval** | 다운로드할 스냅샷 간격 (기본값: 12개월) |

---

## XML 포맷 버전

| 기간 | 파일명 패턴 | 루트 태그 | SCV 태그 | 파서 클래스 |
|---|---|---|---|---|
| 2015–2018 | `ClinVarFullRelease_YYYY-MM.xml.gz` | `<ClinVarSet>` | `<ClinVarAssertion>` | `FullReleaseParser` |
| 2019–2021 | `ClinVarVCVRelease_YYYY-MM.xml.gz` | `<ClinVarVariationRelease>` | `<ClinicalAssertion>` | `VCVReleaseParser` |
| 2022+ | `ClinVarVCVRelease_YYYY-MM.xml.gz` | `<ClinVarVariationRelease>` | `<ClinicalAssertion>` | `VCVReleaseParser` (필드 변화 대응) |

포맷 감지: 파일명 패턴 + 루트 태그로 자동 판별.

---

## 공통 출력 인터페이스 (dataclass)

```python
@dataclass
class ParsedSubmission:
    scv_accession: str
    submitter_id: str
    submitter_name: str
    classification: str
    review_status: str
    date_last_evaluated: str | None
    condition: str | None
    origin: str | None

@dataclass
class ParsedVariant:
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
    submissions: list[ParsedSubmission]
```

---

## 다운로드 모듈 (download/)

### ftp.py — FTP 릴리즈 목록 조회

```python
@dataclass
class ReleaseInfo:
    snapshot_date: str   # 'YYYY-MM'
    filename: str        # 'ClinVarVCVRelease_2024-01.xml.gz'
    url: str             # HTTPS URL (wget 다운로드용)
    md5_url: str         # url + '.md5'
    parser_type: str     # 'full' | 'vcv'

list_releases(since='2015', until=None, interval_months=1) → list[ReleaseInfo]
```

- FTP 접속: `ftplib.FTP` → `ftp.ncbi.nlm.nih.gov /pub/clinvar/xml`
- 다운로드 URL은 HTTPS 형식으로 변환 (`https://ftp.ncbi.nlm.nih.gov/...`)
- `--interval 12m` 구현: 지난 선택 날짜로부터 N개월 이상 경과한 첫 번째 릴리즈 선택
- `since`/`until`: `'YYYY'` 또는 `'YYYY-MM'` 모두 허용

### fetcher.py — wget 다운로드 + MD5 검증

```python
download_release(release, dest_dir, *, verify_md5=True, show_progress=True) → Path
```

- `wget -c -O <dest> <url>` (resume 지원, timeout 2시간)
- `verify_md5=True`: `.md5` 파일도 내려받아 `hashlib.md5` 로 검증
- MD5 불일치 시 `RuntimeError` 발생
- NCBI `.md5` 형식: `<hex>  <filename>` 또는 `<hex>` 단독

---

## DB 조회 함수 (query.py)

| 함수 | 설명 |
|---|---|
| `get_variant(conn, variation_id)` | VariantRow 또는 None — variants 테이블 최신 상태 |
| `search_variants(conn, *, gene_symbol, vcv_accession, hgvs_substr, limit)` | 조건 AND 결합, 모두 optional, gene 대소문자 무시 |
| `get_vcv_history(conn, variation_id)` | VCVHistoryRow 리스트 — aggregate diff 이력, 날짜 오름차순 |
| `get_scv_history(conn, variation_id)` | SCVHistoryRow 리스트 — 해당 VCV 전체 SCV diff, 날짜/SCV 오름차순 |
| `get_scv_history_by_accession(conn, scv_accession)` | SCV 단위 이력 — CLI `query` 및 Dash 드릴다운용 |
| `list_snapshots(conn)` | 등록된 스냅샷 인벤토리, 날짜 오름차순 |

반환 타입: `VariantRow`, `VCVHistoryRow`, `SCVHistoryRow` (dataclass, slots=True)

---

## DB 적재 로직 (ingest.py)

```
register_snapshot(conn, snapshot_date, file_path, md5) → snapshot_id
    snapshots 테이블에 등록. 같은 날짜면 기존 id 반환 (멱등).

ingest_snapshot(conn, variants_iter, snapshot_id) → stats
    ParsedVariant 스트림을 받아 diff 방식으로 적재.
    반환: {"variants_upserted": N, "vcv_diffs": N, "scv_diffs": N}
```

**diff 판단 기준**

| 대상 | 비교 기준 | diff 기록 테이블 |
|---|---|---|
| VCV | aggregate_classification 또는 aggregate_review_status 변화 | `variation_history` |
| SCV | classification 또는 review_status 변화 (이전 스냅샷 대비 최신 행 비교) | `submission_history` |

- 신규 변이(prev=None)는 무조건 diff 1건 기록
- `date_last_evaluated` 변화는 diff 트리거 조건 아님 (컬럼으로만 저장)
- `submitters` 테이블은 SCV 처리 시 upsert; `submitter_name=''`인 경우 기존 이름 보존

---

## DB 스키마 개요

```
variants            — VCV 메타데이터 최신 상태 (2.3M rows)
submitters          — submitter 메타데이터 (기관명, ID)
snapshots           — 처리된 스냅샷 인벤토리 (날짜, 파일 경로, MD5)
variation_history   — VCV classification/review_status diff 이력
submission_history  — SCV classification/review_status diff 이력
```

---

## 프로젝트 구조

```
snapshot_clinvar/
├── pyproject.toml              # uv + hatchling, clinvar-tracker 엔트리포인트
├── uv.lock                     # 의존성 잠금 파일
├── CONTEXT.md
├── README.md
├── .gitignore                  # data/ 제외
├── ai_documents/               # 중간 설계 문서 전용
│   └── adr/
│       ├── 001-xml-over-vcf.md
│       ├── 002-adapter-pattern-parser.md
│       └── 003-diff-storage.md
├── src/
│   └── snapshot_clinvar/
│       ├── cli.py              # Click 진입점 (main 함수)
│       ├── download/
│       │   ├── ftp.py          # FTP 탐색, 릴리즈 목록 수집
│       │   └── fetcher.py      # wget 다운로드 + MD5 검증
│       ├── parse/
│       │   ├── base.py         # BaseParser + dataclass 정의
│       │   ├── full_release.py # ClinVarFullRelease 구 포맷 (2015~2018)
│       │   └── vcv_release.py  # ClinVarVCVRelease 신 포맷 (2019~)
│       ├── db/
│       │   ├── schema.py       # 테이블 생성
│       │   ├── ingest.py       # diff 계산 + 적재
│       │   └── query.py        # 시간 추이 조회 함수
│       └── web/
│           ├── app.py          # Plotly-Dash 앱 진입점
│           └── layouts/        # 페이지별 레이아웃 분리
├── tests/
│   ├── parse/
│   │   ├── test_full_release.py
│   │   └── test_vcv_release.py
│   ├── test_ingest.py
│   └── test_query.py
└── data/                       # gitignore 대상
    ├── raw/                    # XML.gz 원본
    └── clinvar_tracker.db      # SQLite DB
```

---

## CLI 명령어

```bash
uv run clinvar-tracker download --since 2015 --interval 12m   # 스냅샷 다운로드
uv run clinvar-tracker ingest --snapshot 2024-01              # DB 적재
uv run clinvar-tracker serve                                   # Dash 앱 실행
uv run clinvar-tracker query VCV000123456                      # 터미널 조회
```

---

## NCBI ClinVar FTP 디렉토리 구조

```
ftp.ncbi.nlm.nih.gov/pub/clinvar/
├── xml/
│   ├── ClinVarVCVRelease_YYYY-MM.xml.gz   # VCV 아카이브 (월별, 2019~)
│   ├── ClinVarFullRelease_YYYY-MM.xml.gz  # Full 아카이브 (월별, ~2018)
│   └── *.md5                              # MD5 체크섬
├── vcf_GRCh38/archive/                    # VCF 날짜별 과거 릴리즈
└── tab_delimited/variant_summary.txt.gz   # TSV 요약 (보조)
```

---

## 참고 프로젝트 (재사용 가능 패턴)

| 프로젝트 | 경로 | 재사용 대상 |
|---|---|---|
| `clinvar_extractor` | `/data/home/fsysy/code/cjm_bio/clinvar_extractor/` | FTP 탐색 로직(`ncbi_ftp_search.py`) |
| `automation` | `/data/script/fsysy/automation/src/automation/clinvar/` | wget 다운로더(`downloader.py`), VCF 파서 패턴 |
| `clinvar_tool` | `/data/script/fsysy/opencode_test/clinvar_tool/` | Click CLI 구조 |
| `clin_bed` | `/data/script/fsysy/clin_bed/src/DOWNLOADS/` | SHA-256/MD5 검증 패턴(`download.py`) |

---

## XML 파싱 구조 상세 (실제 확인)

### ClinVarFullRelease (2015–2018) — FullReleaseParser

```
<ReleaseSet Dated="..." Type="full">
  <ClinVarSet ID="...">
    <RecordStatus>current|removed</RecordStatus>          ← "current"만 처리
    <ReferenceClinVarAssertion ...>
      <ClinVarAccession Acc="RCV..." Type="RCV" .../>     ← RCV 번호 (VCV 아님)
      <ClinicalSignificance DateLastEvaluated="...">      ← 구 포맷
        <ReviewStatus/>  <Description/>
      </ClinicalSignificance>
      <!-- OR 신포맷 혼용: Classifications/GermlineClassification/Description -->
      <MeasureSet Type="Variant" ID="{VariationID}" Acc="VCV..." Version="...">
        <Measure Type="..." ID="...">
          <AttributeSet>
            <Attribute Type="HGVS, coding, RefSeq" MANESelect="true">NM_....:c....</Attribute>
          </AttributeSet>
          <MeasureRelationship Type="variant in gene">
            <Symbol><ElementValue Type="Preferred">GENE</ElementValue></Symbol>
          </MeasureRelationship>
          <SequenceLocation Assembly="GRCh38" Chr="..." positionVCF="..."
              referenceAlleleVCF="..." alternateAlleleVCF="..."/>
        </Measure>
      </MeasureSet>
    </ReferenceClinVarAssertion>
    <ClinVarAssertion ID="...">                           ← SCV (0~N개)
      <ClinVarAccession Acc="SCV..." OrgID="..." SubmitterName="..." Version="..."/>
      <ClinicalSignificance DateLastEvaluated="...">
        <ReviewStatus/>  <Description/>
      </ClinicalSignificance>
      <ObservedIn><Sample><Origin>germline</Origin></Sample></ObservedIn>
      <TraitSet><Trait><Name><ElementValue Type="Preferred">...</ElementValue></Name></Trait></TraitSet>
    </ClinVarAssertion>
  </ClinVarSet>
</ReleaseSet>
```

- VariationID: `MeasureSet/@ID`, VCV 번호: `MeasureSet/@Acc`
- HGVS: `Attribute[@Type='HGVS, coding, RefSeq']` 텍스트 (MANESelect 우선)
- SCV accession attribute: `Acc` (VCVRelease의 `Accession`과 다름)

### ClinVarVCVRelease (2019+) — VCVReleaseParser

```
<ClinVarVariationRelease ...>
  <VariationArchive RecordType="classified|included" VariationID="..." Accession="VCV...">
    <ClassifiedRecord>
      <SimpleAllele ...><GeneList/><Location/><HGVSlist/></SimpleAllele>
      <Classifications><GermlineClassification><ReviewStatus/><Description/></GermlineClassification></Classifications>
      <ClinicalAssertionList>
        <ClinicalAssertion ID="...">
          <ClinVarAccession Accession="SCV..." OrgID="..." SubmitterName="..." Type="SCV" Version="..."/>
          <Classification DateLastEvaluated="..."><ReviewStatus/><GermlineClassification/></Classification>
          <ObservedInList/><TraitSet/>
        </ClinicalAssertion>
      </ClinicalAssertionList>
    </ClassifiedRecord>
  </VariationArchive>
</ClinVarVariationRelease>
```

- RecordType="included" 스킵 (ClassifiedRecord 없음)
- SCV accession attribute: `Accession` (FullRelease의 `Acc`와 다름)

---

## 구현 현황 (2026-05-22) — 전체 테스트 109 passed

| 모듈 | 파일 | 상태 |
|---|---|---|
| 데이터 모델 | `parse/base.py` | ✅ 완료 |
| VCV 파서 (2019+) | `parse/vcv_release.py` | ✅ 완료 · 테스트 7개 |
| Full 파서 (2015~2018) | `parse/full_release.py` | ✅ 완료 · 테스트 9개 |
| DB 스키마 | `db/schema.py` | ✅ 완료 (WAL + FK, 5테이블 3인덱스) |
| DB 적재·Diff | `db/ingest.py` | ✅ 완료 · 테스트 10개 |
| DB 조회 | `db/query.py` | ✅ 완료 · 테스트 20개 |
| FTP 탐색 | `download/ftp.py` | ✅ 완료 · 테스트 포함 |
| 다운로더 | `download/fetcher.py` | ✅ 완료 · 테스트 포함 (24개 공유) |
| CLI | `cli.py` | ✅ 완료 (download/ingest/query/serve 4개 명령) |
| 웹 대시보드 | `web/app.py` | ✅ 완료 (Plotly-Dash, 검색+시각화) · 테스트 39개 |

---

## 기술 스택

| 구분 | 선택 |
|---|---|
| FTP 접속 | `ftplib` (표준 라이브러리) |
| HTTP 다운로드 | `wget` subprocess (resume 지원) |
| 무결성 검증 | MD5 (`hashlib`) |
| XML 파싱 | `xml.etree.ElementTree` (iterparse로 스트리밍) |
| DB | SQLite (`sqlite3` 표준 라이브러리) |
| CLI | `click>=8.1` |
| 웹 UI | `plotly>=5.22` + `dash>=2.17` |
| 진행률 | `tqdm>=4.66` |
| 패키지 관리 | `uv` + `hatchling` |
| 테스트 | `pytest>=8.0` |
| 린터 | `ruff>=0.4` (line-length=120) |

### pyproject.toml 핵심 설정

```toml
[project]
name = "snapshot-clinvar"
requires-python = ">=3.11"

[project.scripts]
clinvar-tracker = "snapshot_clinvar.cli:main"

[tool.hatch.build.targets.wheel]
packages = ["src/snapshot_clinvar"]

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["src"]
```

`uv run clinvar-tracker <command>` 형태로 실행.

---

## 웹 대시보드 (web/app.py)

`create_app(db: sqlite3.Connection) → dash.Dash` 로 앱 인스턴스를 생성. `cli.py serve` 커맨드에서 호출.

**주요 동작**

- 검색 바: 유전자명 · VCV accession · VariationID(숫자) · HGVS 키워드 입력 → 버튼 클릭 또는 Enter
- 결과 테이블: single row 선택 가능 (`selected_rows` 기반 콜백)
- 상세 패널: 행 선택 시 채워짐
  - 변이 기본 정보 (VCV, Gene, HGVS, GRCh38, 분류, Review status)
  - VCV 분류 변경 이력 — step chart (line_shape='hv'), 분류별 마커 색 구분
  - SCV 분류 변경 이력 테이블 (페이지네이션)

**콜백마다 새 DB 연결 사용** — SQLite 스레드 안전성 보장. in-memory DB는 미지원(ValueError).

**검색 우선순위**
1. `VCV` 로 시작 → vcv_accession 정확 일치
2. 숫자만 → variation_id 직접 조회
3. 그 외 → gene_symbol 일치, 없으면 hgvs_substr 검색

---

## 기존 다운로드된 데이터

| 경로 | 내용 |
|---|---|
| `/data/script/fsysy/Insight-V/database/clinvar_20260201.vcf.gz` | 2026-02-01 스냅샷 VCF (보조 참조용) |
