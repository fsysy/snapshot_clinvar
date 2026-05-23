# analyze 기능 구현 스펙

## 목적

임상 기관이 보고한 VUS 변이를 언제 재평가해야 하는지 데이터 근거를 제공한다.  
출력: **KM 중앙 생존시간 = 단일 권고 주기(년)** + 유전자별 상세 분포.

---

## 분류 그룹 정의

```python
VUS_LABELS = frozenset({
    "Uncertain significance",
    "Conflicting classifications of pathogenicity",
    "Conflicting interpretations of pathogenicity",
    "conflicting data from submitters",
})

PATHOGENIC_LABELS = frozenset({
    "Pathogenic",
    "Likely pathogenic",
    "Pathogenic/Likely pathogenic",
    "Pathogenic, low penetrance",
    "Likely pathogenic, low penetrance",
    "Pathogenic, risk factor",
    "Pathogenic; other",
    "Pathogenic, other",
})

BENIGN_LABELS = frozenset({
    "Benign",
    "Likely benign",
    "Benign/Likely benign",
})
```

---

## 신규 모듈: `src/snapshot_clinvar/analyze/`

```
analyze/
├── __init__.py
├── cohort.py     # VUS 코호트 추출 (SQL)
├── survival.py   # Kaplan-Meier 계산
└── report.py     # 터미널 출력 / CSV / JSON 포맷팅
```

---

## cohort.py

### `build_vus_cohort(conn, since_year="2019") → pd.DataFrame`

**목적**: variation_history에서 VUS 코호트를 추출한다.

**반환 컬럼**:

| 컬럼 | 타입 | 설명 |
|---|---|---|
| `variation_id` | int | |
| `gene_symbol` | str | variants 테이블에서 JOIN |
| `t0_date` | str | 첫 VUS 스냅샷 (YYYY-MM) |
| `resolve_date` | str \| None | 첫 Resolve event 스냅샷 |
| `resolve_direction` | str \| None | `"pathogenic"` \| `"benign"` |
| `duration_years` | float | (resolve_date or 최신스냅샷) - t0_date, 월 단위 → 년 변환 |
| `event` | bool | True = Resolve event 발생 |

**SQL 로직**:

```sql
-- 1) 각 변이의 첫 VUS 시점 (since_year 이후만)
WITH first_vus AS (
    SELECT variation_id, MIN(snapshot_date) AS t0_date
    FROM variation_history
    WHERE aggregate_classification IN (VUS_LABELS)
      AND snapshot_date >= '{since_year}-01'
    GROUP BY variation_id
),
-- 2) t0 이후 첫 Resolve event
first_resolve AS (
    SELECT vh.variation_id,
           MIN(vh.snapshot_date) AS resolve_date,
           vh.aggregate_classification AS resolve_cls
    FROM variation_history vh
    JOIN first_vus fv ON vh.variation_id = fv.variation_id
    WHERE vh.snapshot_date > fv.t0_date
      AND vh.aggregate_classification IN (P_LP_LABELS | B_LB_LABELS)
    GROUP BY vh.variation_id
)
SELECT
    fv.variation_id,
    v.gene_symbol,
    fv.t0_date,
    fr.resolve_date,
    fr.resolve_cls
FROM first_vus fv
JOIN variants v ON fv.variation_id = v.variation_id
LEFT JOIN first_resolve fr ON fv.variation_id = fr.variation_id
```

**duration 계산**:
- 관찰 종료점 = `resolve_date` (있으면) or 최신 스냅샷 날짜 (`SELECT MAX(snapshot_date) FROM snapshots`)
- 월 수 = `(end_year - t0_year) * 12 + (end_month - t0_month)`
- `duration_years = months / 12.0`  (최소 1개월 보장)

---

## survival.py

### `KMResult` dataclass

```python
@dataclass
class KMResult:
    n_total: int
    n_resolved: int
    median_years: float | None       # None = 50% 미도달
    ci_lower: float | None           # 95% CI
    ci_upper: float | None
    at_1yr: float                    # % resolved at 1yr
    at_2yr: float
    at_3yr: float
    at_5yr: float
    kmf: object                      # KaplanMeierFitter (plotting용)
```

### `compute_overall(cohort_df) → KMResult`

```python
from lifelines import KaplanMeierFitter

def compute_overall(df: pd.DataFrame) -> KMResult:
    kmf = KaplanMeierFitter()
    kmf.fit(df["duration_years"], event_observed=df["event"], label="All VUS")
    median = kmf.median_survival_time_
    ...
```

### `compute_by_direction(cohort_df) → dict[str, KMResult]`

- `"pathogenic"`: VUS → P/LP 코호트
- `"benign"`: VUS → B/LB 코호트

### `compute_gene_breakdown(cohort_df, min_variants=10) → pd.DataFrame`

유전자별 KM 계산. `min_variants` 미만인 유전자는 제외.

반환 컬럼: `gene_symbol`, `n_total`, `n_resolved`, `median_years`, `at_1yr`, `at_2yr`, `at_3yr`, `at_5yr`

---

## report.py

### `format_table(overall, by_direction, gene_df) → str`

터미널 출력 예시:

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
 VUS 재평가 권고 주기 분석  (코호트: 2019-01 ~ 2026-01)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
 전체 VUS 코호트
   대상 변이 수   : 123,456
   Resolve된 변이 : 45,678 (37.0%)
   권고 재평가 주기: 관찰 기간 내 미도달 (7년 시점 37% resolve)

 방향별
   → P/LP : 중앙값  4.2년  (1yr 8%, 3yr 22%, 5yr 31%)
   → B/LB : 중앙값  3.1년  (1yr 12%, 3yr 35%, 5yr 48%)

 유전자별 상위 10개 (resolve율 기준)
 유전자      대상   Resolved  중앙값   1yr   2yr   3yr   5yr
 ────────   ──────  ────────  ──────  ────  ────  ────  ────
 BRCA1       1,234      892   2.3yr   18%   42%   61%   78%
 BRCA2       1,102      780   2.5yr   16%   39%   58%   74%
 ...
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

### `format_json(overall, by_direction, gene_df) → str`

```json
{
  "cohort_since": "2019-01",
  "generated_at": "2026-05-23",
  "overall": {
    "n_total": 123456,
    "n_resolved": 45678,
    "resolve_rate": 0.370,
    "median_years": null,
    "at_1yr": 0.08, "at_2yr": 0.18, "at_3yr": 0.28, "at_5yr": 0.37
  },
  "by_direction": {
    "pathogenic": { "median_years": 4.2, ... },
    "benign":     { "median_years": 3.1, ... }
  },
  "by_gene": [ ... ]
}
```

### `write_csv(gene_df, path)`

유전자별 테이블을 CSV로 저장.

---

## cli.py 추가: `analyze` 명령

```python
@main.command()
@click.option("--db", "db_path", default=str(_DEFAULT_DB), show_default=True,
              type=click.Path(), help="SQLite DB 경로")
@click.option("--since", default="2019", show_default=True,
              help="코호트 시작 연도 (left-truncation 제거)")
@click.option("--min-variants", default=10, show_default=True,
              help="유전자별 최소 변이 수 (미만 시 유전자별 결과에서 제외)")
@click.option("--out", default=None, metavar="PATH",
              help="결과 저장 경로 (--format에 따라 .json 또는 .csv)")
@click.option("--format", "fmt", default="table", show_default=True,
              type=click.Choice(["table", "json", "csv"]),
              help="출력 형식")
def analyze(db_path, since, min_variants, out, fmt):
    """VUS 재분류 패턴을 분석해 재평가 권고 주기를 산출한다."""
    from snapshot_clinvar.analyze.cohort import build_vus_cohort
    from snapshot_clinvar.analyze.survival import (
        compute_overall, compute_by_direction, compute_gene_breakdown
    )
    from snapshot_clinvar.analyze.report import format_table, format_json, write_csv

    db = _open_db(Path(db_path))
    click.echo(f"VUS 코호트 추출 중... (since={since})")
    cohort = build_vus_cohort(db, since_year=since)
    click.echo(f"  → {len(cohort):,}개 변이 추출")

    overall = compute_overall(cohort)
    by_direction = compute_by_direction(cohort)
    gene_df = compute_gene_breakdown(cohort, min_variants=min_variants)

    if fmt == "table":
        result = format_table(overall, by_direction, gene_df)
        click.echo(result)
        if out:
            Path(out).write_text(result)
    elif fmt == "json":
        result = format_json(overall, by_direction, gene_df)
        click.echo(result)
        if out:
            Path(out).write_text(result)
    elif fmt == "csv":
        if out:
            write_csv(gene_df, Path(out))
            click.echo(f"저장 완료: {out}")
        else:
            click.echo(gene_df.to_csv(index=False))

    db.close()
```

---

## Dash 탭 추가 (CLI 이후 2단계)

`web/app.py`에 새 탭 추가:

- **탭 1**: 기존 변이 검색 + KM 곡선 (현재)
- **탭 2**: 재평가 주기 분석
  - 전체 KM 곡선 (인터랙티브, `plotly.graph_objects.Figure`)
  - 방향별(→P/LP, →B/LB) 비교 곡선
  - 유전자 선택 드롭다운 → 해당 유전자 KM 곡선 오버레이
  - 유전자별 통계 DataTable (정렬 가능)

콜백 로직은 `analyze/` 모듈을 직접 호출 (코드 중복 없음).

---

## 의존성 추가

```toml
# pyproject.toml
dependencies = [
    ...
    "lifelines>=0.29",   # KM 생존분석 (pandas 포함)
]
```

설치: `uv add lifelines`

---

## 구현 순서

1. `uv add lifelines`
2. `src/snapshot_clinvar/analyze/__init__.py` (빈 파일)
3. `analyze/cohort.py` — SQL 쿼리 + DataFrame 반환
4. `analyze/survival.py` — KMResult + 세 함수
5. `analyze/report.py` — 세 가지 출력 포맷
6. `cli.py` — `analyze` 명령 추가
7. `tests/test_analyze.py` — cohort 추출, KM 계산, 포맷 단위 테스트
8. `web/app.py` — Dash 탭 2 추가

---

## 테스트 픽스처 설계

```python
# tests/test_analyze.py
@pytest.fixture
def db(tmp_path):
    # BRCA1: 5개 변이 (3개 VUS→P/LP resolve, 2개 미resolve)
    # TP53:  3개 변이 (1개 VUS→B/LB resolve, 2개 미resolve)
    # 스냅샷: 2019-01, 2021-01, 2023-01, 2026-01
    ...
```

검증 항목:
- VUS 코호트 크기 정확성
- censored vs event 분류
- duration_years 계산 (월 단위 반올림)
- KM 중앙값이 None일 때 출력 포맷
- min_variants 필터 작동
