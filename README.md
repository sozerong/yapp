# 솔로 크리스마스 데이터 API

서울 실시간 121곳의 인구, 성별, 나이대, 혼잡도로 커플 지수와 혼밥 적합도를 계산해 제공합니다.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/sozerong/yapp)

## 실행

```
cp .env.example .env        # SEOUL_API_KEY 입력
python3 -m pip install -r requirements.txt
python3 -m uvicorn api:app --host 0.0.0.0 --port 8000
```

- 데이터 화면: `http://localhost:8000`
- API 문서: `http://localhost:8000/docs`

서버가 5분마다 새 값을 받습니다. 프로세스는 1개만 실행합니다.

## API

| 주소 | 내용 |
|---|---|
| `/analyze?q=홍대` | 장소 분석: 인구, 성비, 나이대, 혼잡도, 커플 지수, 혼밥 적합도, 12시간 예측, 대안 |
| `/places?gu=강남구&concept=solo_meal` | 순위. `concept`: calm, solo_meal, female, male, young, twenties, thirties, local, soon_calm |
| `/gu` | 자치구 25곳의 실시간 장소 요약. 중랑구는 실시간 장소가 없음 |
| `/estimate?gu=강남구&day=금&hour=19` | 요일별 과거 데이터 기반 추정치: 인구, 남녀 비율, 나이대. 최근 4주 같은 요일 평균 |
| `/course?q=명동&stops=3` | 이후 코스 |
| `/restaurants?q=홍대&max_price=15000` | 식당: 메뉴, 가격, 영업시간, 지하철 거리 |
| `/events?day=2026-12-25&free=true` | 그날 열리는 행사 |
| `/traffic?q=잠실` | 지하철 도착, 도로, 통제, 날씨 |
| `/forecast?day=24&hour=19` | 크리스마스 예보. `forecast.json`이 있을 때만 응답 |
| `/raw` | 121곳 전체 값 |

`solo_meal`은 상권 값이 없는 약 40곳에서 `null`입니다.

## 계산

- 커플 지수 = 혼잡 단계(1~4) × (20·30대 비율 ÷ 32.7%) ÷ 7.2 × 100. 커플 수를 센 값이 아니라 커플이 많을 가능성을 추정한 값입니다.
- 혼밥 적합도 = (8 − 식당 업종 결제 단계 평균 − 혼잡 단계) ÷ 6 × 100

## 출처

서울 열린데이터광장: 실시간 인구(OA-21778), 실시간 상권(OA-22385), 실시간 도시데이터(OA-21285), 문화행사(OA-15486), 생활인구(OA-23016, 서울특별시·KT), 관광 음식점(TbVwRestaurants). 행정동 경계는 통계청 SGIS 자료를 가공한 [vuski/admdongkor](https://github.com/vuski/admdongkor)(CC BY 4.0)를 단순화해 사용했습니다.
