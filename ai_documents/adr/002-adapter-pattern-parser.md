# ADR-002: XML 파서 어댑터 패턴 채택

## 상태

확정

## 배경

ClinVar XML은 2015년부터 현재까지 포맷이 크게 바뀌었다.

| 기간 | 루트 태그 | SCV 태그 |
|---|---|---|
| 2015–2018 | `<ClinVarSet>` | `<ClinVarAssertion>` |
| 2019–2021 | `<ClinVarVariationRelease>` | `<ClinicalAssertion>` |
| 2022+ | `<ClinVarVariationRelease>` | `<ClinicalAssertion>` (필드 일부 변경) |

## 결정

포맷별 Parser 클래스(`FullReleaseParser`, `VCVReleaseParser`)를 구현하고,
`BaseParser` 추상 클래스로 공통 인터페이스를 강제한다.
출력은 항상 `ParsedVariant` / `ParsedSubmission` dataclass로 통일한다.
파서 선택은 파일명 패턴과 루트 태그 감지로 자동화한다.

## 근거

포맷 간 XPath·태그명이 완전히 달라 단일 파서 내 분기로 처리하면
코드가 빠르게 난독화된다. 어댑터 패턴은:

- 각 포맷을 독립적으로 테스트 가능
- 신규 포맷 추가 시 기존 파서 무수정
- `db/ingest.py`가 포맷을 전혀 알 필요 없음 (dataclass만 받음)

## 트레이드오프

| | 어댑터 패턴 | 단일 파서 + 분기 |
|---|---|---|
| 초기 구현량 | 많음 | 적음 |
| 포맷 추가 비용 | 낮음 | 높음 |
| 테스트 격리 | 우수 | 어려움 |
| 코드 가독성 | 높음 | 포맷 증가 시 급락 |
