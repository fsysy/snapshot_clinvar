# VUS 재분류 패턴 분석 — 논문 참고 자료

> **생성일**: 2026-05-23  
> **데이터 출처**: NCBI ClinVar archived releases (2015-01 ~ 2026-01, 연간 1회 스냅샷)  
> **분석 도구**: snapshot_clinvar v0.1.0 (`clinvar-tracker analyze`)  
> **통계 방법**: Kaplan-Meier 생존분석 (`lifelines` v0.30.3)

---

## 1. 연구 배경 및 목적

임상 유전자 검사 기관은 변이(variant)를 보고한 이후 해당 변이의 임상적 의의(classification)가 변경될 경우 환자에게 재통보해야 할 의무가 있다. 그러나 현재 재평가 주기에 대한 표준 지침은 기관마다 상이하며, 데이터 기반 권고치가 부족한 상황이다.

본 분석은 ClinVar의 시계열 스냅샷 데이터를 활용해 **"VUS(Variant of Uncertain Significance)로 처음 보고된 변이가 얼마나 빠르게 재분류되는가"** 를 정량적으로 측정하고, 임상 재평가 주기의 데이터 근거를 제시하는 것을 목적으로 한다.

---

## 2. 데이터 및 방법

### 2.1 데이터 소스

| 항목 | 내용 |
|---|---|
| 데이터베이스 | NCBI ClinVar |
| 파일 형식 | XML (ClinVarFullRelease, ClinVarVariationRelease, ClinVarVCVRelease) |
| 스냅샷 기간 | 2015-01 ~ 2026-01 (연간 1월 기준, 12개 스냅샷) |
| 분석 기준 | VCV (VariationArchive) aggregate classification |

### 2.2 코호트 정의

**VUS 코호트** (분석 대상):

- 2019-01 이후 처음 VUS-군으로 등장한 변이 (left-truncation 편향 제거)
- VUS-군 정의:

```
"Uncertain significance"
"Conflicting classifications of pathogenicity"
"Conflicting interpretations of pathogenicity"
"conflicting data from submitters"
```

- 2019년 기준점 선택 근거: 2019년부터 VCVRelease 포맷으로 전환되어 SCV 단위 데이터의 신뢰도가 향상됨

**제외 기준**: `not provided`, `other`, `drug response`, `risk factor` 등 임상적 분류가 아닌 레코드

### 2.3 Resolve event 정의

VUS 코호트 변이의 VCV aggregate classification이 아래 군으로 처음 전환된 시점:

| 방향 | 포함 분류 |
|---|---|
| **→ P/LP** | Pathogenic, Likely pathogenic, Pathogenic/Likely pathogenic, Pathogenic (low penetrance) 등 |
| **→ B/LB** | Benign, Likely benign, Benign/Likely benign |

### 2.4 통계 방법

- **생존분석**: Kaplan-Meier estimator
  - Event: Resolve event 발생
  - Censored: 2026-01 스냅샷 시점까지 분류 변화 없음 (right-censoring)
  - t=0: 해당 변이의 VUS 첫 등장 스냅샷 날짜
  - duration: 월 단위 계산 후 년 변환 (최소 1개월)
- **단일 권고치**: KM 중앙 생존시간 (50% resolve 도달 시점)
- **보조 지표**: 1년·2년·3년·5년 시점 누적 resolve율

---

## 3. 결과

### 3.1 전체 코호트

| 항목 | 수치 |
|---|---|
| 분석 대상 VUS 변이 수 | **2,211,817개** |
| 관찰 기간 내 Resolve된 변이 | **44,284개 (2.0%)** |
| KM 중앙 생존시간 (권고 재평가 주기) | **관찰 기간 내 미도달** (< 50% resolve) |
| 1년 시점 누적 resolve율 | 1.0% |
| 2년 시점 누적 resolve율 | 1.9% |
| 3년 시점 누적 resolve율 | 3.3% |
| 5년 시점 누적 resolve율 | 5.8% |
| 관찰 기간 (최대) | 7년 (2019-01 ~ 2026-01) |

> **해석**: 7년 관찰 기간 내에 전체 VUS의 94.2%가 여전히 미해결 상태로 남아 있다. KM 중앙값이 관찰 기간 내에 도달하지 않는다는 것은 **"절반의 VUS가 resolve되는 데 7년 이상이 걸린다"** 는 것을 의미한다.

---

### 3.2 방향별 분석

| 방향 | Resolve된 수 | Resolve율 | 1yr | 3yr | 5yr |
|---|---|---|---|---|---|
| VUS → P/LP (위험 상향) | 12,545 | 0.57% | 0.25% | 0.84% | 1.65% |
| VUS → B/LB (위험 해소) | 31,739 | 1.43% | 0.76% | 2.48% | 4.23% |

> **해석**: Resolve되는 경우의 **71.5%는 B/LB 방향**으로 이루어진다. P/LP로의 상향 재분류는 B/LB의 약 1/3 수준이며, 5년 시점에도 1.65%에 불과하다. 이는 증거 누적이 변이의 "무해성"을 먼저 확립하는 경향을 반영한다.

---

### 3.3 유전자별 분석 (min. 100개 VUS, n=5,206 유전자)

**상위 25개 유전자 (resolve율 기준)**

| Gene | VUS 수 | Resolved | Resolve율 | 중앙값 | 1yr% | 3yr% | 5yr% |
|---|---|---|---|---|---|---|---|
| MAP3K20 | 193 | 44 | 22.8% | >obs | 8.9% | 24.8% | 24.8% |
| EHMT1 | 938 | 209 | 22.3% | >obs | 9.7% | 25.3% | 39.8% |
| CRX | 277 | 55 | 19.9% | >obs | 3.2% | 18.2% | 30.7% |
| PAH | 354 | 68 | 19.2% | >obs | 4.8% | 12.8% | 26.0% |
| GABRB2 | 254 | 48 | 18.9% | >obs | 9.4% | 21.1% | 32.1% |
| PURA | 206 | 38 | 18.4% | >obs | 6.0% | 20.1% | 40.9% |
| GCK | 494 | 89 | 18.0% | >obs | 6.9% | 20.6% | 32.7% |
| KCNK4 | 271 | 48 | 17.7% | >obs | 3.9% | 36.7% | 36.7% |
| FOXG1 | 314 | 54 | 17.2% | **7.0yr** | 11.3% | 21.9% | 35.7% |
| SATB2 | 226 | 38 | 16.8% | >obs | 8.5% | 18.0% | 25.7% |
| KCNB1 | 393 | 66 | 16.8% | >obs | 8.2% | 20.1% | 26.4% |
| MTOR | 1,222 | 199 | 16.3% | >obs | 8.2% | 19.9% | 31.5% |
| RNF13 | 168 | 27 | 16.1% | >obs | 5.2% | 30.2% | 30.2% |
| CDKL5 | 575 | 91 | 15.8% | >obs | 8.1% | 20.4% | 29.1% |
| CYFIP2 | 487 | 77 | 15.8% | >obs | 10.1% | 27.2% | 27.2% |
| MECP2 | 524 | 80 | 15.3% | >obs | 4.6% | 16.4% | 27.9% |
| DYRK1A | 409 | 62 | 15.2% | >obs | 8.3% | 18.0% | 24.8% |
| CACNA1E | 978 | 148 | 15.1% | >obs | 12.7% | 22.8% | 23.9% |
| RAI1 | 1,195 | 180 | 15.1% | >obs | 10.3% | 23.3% | 26.1% |
| RHOBTB2 | 393 | 59 | 15.0% | >obs | 11.0% | 21.5% | 30.2% |
| ACVRL1 | 340 | 51 | 15.0% | >obs | 6.8% | 14.9% | 25.6% |
| ENG | 562 | 84 | 14.9% | >obs | 4.3% | 13.4% | 25.3% |
| SLC6A1 | 422 | 63 | 14.9% | >obs | 6.1% | 15.7% | 28.3% |
| NEDD4L | 430 | 64 | 14.9% | >obs | 8.1% | 17.7% | 24.6% |

> **>obs** = 관찰 기간(7년) 내에 KM 중앙값 미도달  
> **FOXG1만 유일하게 KM 중앙값(7.0년) 도달** (n ≥ 100 기준)

---

## 4. 고찰

### 4.1 주요 발견

1. **전체 VUS의 연간 재분류율은 약 1%** 수준이다. 5년이 경과해도 5.8%만이 resolve되며, 이는 기존 일부 연구들의 추정치와 유사한 범위에 있다.

2. **재분류 방향의 비대칭성**: B/LB 방향(71.5%)이 P/LP 방향(28.5%)보다 약 2.5배 많다. 임상적으로는 P/LP 상향 재분류가 더 중요한 함의를 가지지만, 발생 빈도는 낮다.

3. **유전자별 이질성**: 상위 유전자(EHMT1, MTOR, FOXG1 등)의 5년 resolve율은 15~40%로 전체 평균(5.8%)의 3~7배에 달한다. 이는 임상 활동성이 높은 유전자일수록 빠른 증거 누적이 이루어짐을 시사한다.

4. **단일 권고 주기의 한계**: 전체 코호트에서 KM 중앙값이 7년 관찰 기간 내에 도달하지 않는다. 이는 "N년마다 재평가"라는 단일 정책보다 **유전자별 차등 주기**가 필요함을 데이터가 지지한다.

### 4.2 한계점

1. **관찰 기간 제한**: 최대 7년(2019-2026). 장기 데이터가 없어 10년 이상 시점의 resolve율을 추정할 수 없다.

2. **스냅샷 간격**: 연간 1회 스냅샷 사용. 실제 재분류 시점이 정확히 언제인지 ±12개월 오차가 있다.

3. **ClinVar 편향**: ClinVar에 등록된 변이는 활발하게 연구되는 유전자에 집중되어 있어, 희귀 유전자의 재분류율은 과소평가될 수 있다.

4. **Submitter 편향**: 같은 변이를 여러 기관이 보고할 경우 aggregate classification이 NCBI 자체 알고리즘으로 결정되며, 이 알고리즘의 변경이 인위적인 재분류로 집계될 수 있다.

5. **Left-truncation**: 2019년 이전부터 VUS였던 변이를 분석에서 제외했다. 이 변이들을 포함하면 전체 resolve율이 더 낮아질 가능성이 있다.

---

## 5. 임상적 제언 (데이터 기반)

| 구분 | 권고 내용 | 근거 |
|---|---|---|
| **전체 정책** | 단일 주기 설정보다 유전자별 차등 주기 필요 | KM 중앙값 7년 미도달 |
| **고해소율 유전자** (EHMT1, MTOR, FOXG1 등) | 3년 주기 재평가 권고 | 5년 내 15~40% resolve |
| **저해소율 유전자** | 5년 이상 주기 가능 | 연간 재분류율 < 1% |
| **P/LP 다운그레이드 모니터링** | 별도 모니터링 시스템 필요 | 전체의 0.57% 발생, 빈도 낮으나 영향 큼 |

---

## 6. 참고 문헌 (관련 선행 연구)

> 아래는 본 분석과 관련된 선행 연구 목록 (추후 보완 필요):

- Deignan JL et al. (2019). "Points to consider in the reevaluation and reanalysis of genomic findings in clinical genetic testing." *Genetics in Medicine*.
- Slavin TP et al. (2018). "The VUS dilemma and approaches to address reclassification." *Clinical Genetics*.
- Mersch J et al. (2018). "Frequency of pathogenic germline variants in cancer susceptibility genes in patients undergoing hereditary cancer testing." *JAMA*.
- Pepin MG et al. (2021). "Variant reclassification following reanalysis at a pediatric center." *American Journal of Medical Genetics*.

---

## 7. 재현 방법

```bash
# 데이터 다운로드 (12개 스냅샷, ~19GB)
uv run clinvar-tracker download --since 2015 --interval 12m

# DB 적재
uv run clinvar-tracker ingest

# 재분류 분석 실행 (2019년 이후 코호트, 유전자별 최소 100개)
uv run clinvar-tracker analyze --since 2019 --min-variants 100 --format json --out result.json

# 또는 table 형식으로 터미널 출력
uv run clinvar-tracker analyze --since 2019 --min-variants 100

# 대시보드 (KM 곡선 인터랙티브 시각화)
uv run clinvar-tracker serve
```

---

*분석 재현을 위한 전체 코드: `/data/script/fsysy/snapshot_clinvar/`*
