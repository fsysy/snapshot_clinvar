# ADR-001: Primary 데이터 소스로 XML 선택

## 상태

확정

## 배경

ClinVar는 동일한 데이터를 VCF와 XML 두 형식으로 제공한다.
VCF는 파싱이 단순하고 파일 크기가 작지만, XML은 훨씬 풍부한 정보를 담고 있다.

## 결정

`ClinVarVCVRelease_YYYY-MM.xml.gz` (2019+) 및
`ClinVarFullRelease_YYYY-MM.xml.gz` (2015–2018) XML을 primary 소스로 사용한다.
VCF는 보조(좌표 기반 조회) 용도로만 선택적 참조한다.

## 근거

이 시스템의 핵심 기능인 **submitter(SCV)별 분류 추적**은 VCF로 불가능하다.

- VCF의 `CLNSIG` 필드: 여러 submitter를 합산한 aggregate classification만 포함
- VCF에는 SCV accession, submitter명, 개별 submitter 분류, 개별 review status가 없음
- XML의 `<ClinicalAssertion>` (구 포맷: `<ClinVarAssertion>`) 에만 SCV 레벨 데이터 존재

## 트레이드오프

| | XML | VCF |
|---|---|---|
| SCV 추적 | 가능 | 불가 |
| 파일 크기 | 1–2 GB (압축) | 50–100 MB |
| 파싱 복잡도 | 높음 | 낮음 |
| 포맷 버전 관리 | 필요 (3종) | 단순 |

파일 크기·파싱 복잡도는 iterparse 스트리밍 + 어댑터 패턴으로 대응한다.
