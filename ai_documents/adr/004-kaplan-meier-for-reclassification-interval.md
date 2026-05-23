# Kaplan-Meier 생존분석으로 VUS 재분류 주기 추정

VUS 재평가 권고 주기를 계산할 때 단순 중앙값 대신 Kaplan-Meier(KM) 생존분석을 사용한다.

관찰 기간(2019–2026) 내에 아직 분류가 바뀌지 않은 VUS가 다수 존재한다(우도중단, right-censoring). 이를 무시하고 "resolve된 변이만"의 평균·중앙값을 계산하면 실제보다 빠른 주기가 나와 임상 정책을 잘못 안내한다. KM은 censored observation을 올바르게 처리해 편향 없는 중앙 생존시간을 제공한다.

## Considered Options

- **단순 중앙값(resolved only)**: 구현이 쉽지만 censored 케이스 무시 → 과소추정 편향
- **고정 구간 비율**: "3년 내 resolve 비율"은 직관적이지만 단일 권고치로 환산하기 어색
- **KM + 구간 비율 병행(채택)**: KM 중앙값이 권고치, 연도별 비율이 보조 근거

## Consequences

- `lifelines` 라이브러리 의존성 추가 (pandas 포함)
- KM 중앙값은 50% 미만이 resolve된 경우 계산 불가 → "관찰 기간 내 미도달, N년 시점 Y% resolve"로 대체 표현
