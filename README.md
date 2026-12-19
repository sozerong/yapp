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
| `/judge?q=성수&date=2026-12-25&hour=17&purpose=walk&tolerance=some&age=20&sex=M` | 결과 화면 전체: 판정 4단계, 커플 밀도, 혼잡도, 시간대별 흐름, 또래·이성, 혼밥, 대신 여기, 이후 코스, 블록 순서 |
| `/ranking?chip=shelter&date=2026-12-25&hour=17` | 순위. `chip`: shelter 솔로 대피소, calm 기 안 빨리는 곳, meet 인연 명당, solo_meal 혼밥 눈치 제로, hidden 의외로 한산한 명소, kyobo 오늘의 교보문고 |
| `/kyobo?sex=M` | 교보문고 15개 지점 일대의 오늘 남녀 비율, 나이대, 혼잡도, 영업시간, 문 닫을 때까지의 혼잡도 |
| `/recommend?date=2026-12-25&hour=17&age=20&interest=walk&interest=cafe` | 추천 장소 카드 1곳. `interest`: exhibition, movie, cafe, walk, shopping, food |
| `/map?date=2026-12-25&hour=17` | 그 날짜·시각의 121곳 혼잡도, 커플 밀도, 쾌적 점수 |
| `/analyze?q=홍대` | 장소 분석: 인구, 성비, 나이대, 혼잡도, 커플 지수, 혼밥 적합도, 12시간 예측, 대안 |
| `/places?gu=강남구&concept=solo_meal` | 순위. `concept`: calm, solo_meal, female, male, young, twenties, thirties, local, soon_calm |
| `/gu` | 자치구 25곳의 실시간 장소 요약. 중랑구는 실시간 장소가 없음 |
| `/estimate?gu=강남구&day=금&hour=19` | 요일별 과거 데이터 기반 추정치: 인구, 남녀 비율, 나이대. 최근 4주 같은 요일 평균 |
| `/course?q=명동&stops=3` | 이후 코스 |
| `/restaurants?q=홍대&max_price=15000` | 식당: 메뉴, 가격, 영업시간, 지하철 거리 |
| `/events?day=2026-12-25&free=true` | 그날 열리는 행사 |
| `/traffic?q=잠실` | 지하철 도착, 도로, 통제, 날씨 |
| `/raw` | 121곳 전체 값 |

`solo_meal`은 상권 값이 없는 약 40곳에서 `null`입니다.

## 계산

- 커플 밀도(`couple_density`, `couple_index`) = 조건 점수 × (0.4 + 0.2 × 혼잡 단계). 조건 점수는 20·30대 비중 30, 데이트 명소 25, 데이트 업종 결제 20, 방문객 15, 성비 균형 10의 가중 평균이며 값이 없는 항목은 빼고 계산합니다. 커플 수를 센 값이 아닙니다.
- 솔로 쾌적 = 100 − (w × 커플 밀도 + (1 − w) × 혼잡 점수). w는 any 0.2, some 0.6, none 0.8
- 데이트 명소 30곳은 팀이 직접 정한 `seoul_date_places_30.csv`입니다. `weight` 열을 넣으면 0.5처럼 낮춰 반영합니다.
- 혼밥 적합도 = (8 − 식당 업종 결제 단계 평균 − 혼잡 단계) ÷ 6 × 100

## 날짜별 추정

`history.py`가 2023~2025년 12월 생활인구로 `dates.json`을 만듭니다. 24일과 31일은 평일이었던 해(2024, 2025)를 같은 요일과, 25일은 세 해를 일요일과 비교한 배율을 최근 4주 평균에 곱합니다. 한 해를 빼고 나머지로 맞혀 본 평균 오차는 24일 3.0%, 25일 4.4%, 31일 4.6%이고, 배율 없이 평소 값을 쓰면 5.6%, 6.6%, 9.9%입니다. 동 단위 총인구 기준(8~23시)이며 장소별 혼잡 단계의 정확도는 아닙니다.

날짜별 추정은 `calib.json`(장소별 기준을 2026-12-19 14:50경 값으로 고정)을 쓰므로 실시간 값이 바뀌어도 변하지 않습니다. 다시 만들려면 `python solo_data.py live` 뒤에 `python engine.py`를 실행합니다.

응답의 `kind`는 실측(서울시 현재 값), 예측(서울시 12시간 예측), 추정(위 계산)입니다.

## 출처

서울 열린데이터광장: 실시간 인구(OA-21778), 실시간 상권(OA-22385), 실시간 도시데이터(OA-21285), 문화행사(OA-15486), 생활인구(OA-23016, 서울특별시·KT), 관광 음식점(TbVwRestaurants). 행정동 경계는 통계청 SGIS 자료를 가공한 [vuski/admdongkor](https://github.com/vuski/admdongkor)(CC BY 4.0)를 단순화해 사용했습니다.
