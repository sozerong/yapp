"""솔로 크리스마스 API.  실행: uvicorn api:app --host 0.0.0.0 --port 8000   화면: http://localhost:8000/docs

실시간 값은 서버가 5분마다 스스로 새로 받는다. 프로세스는 1개만 띄운다.
"""
import json, re, threading, time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import date, datetime
from enum import Enum
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

import engine
import solo_data as sd


def refresh():
    while True:
        try:
            sd.live()
        except (Exception, SystemExit) as e:  # 실패해도 서버는 직전 값으로 계속 응답
            print("실시간 갱신 실패:", type(e).__name__)
        time.sleep(300)


@asynccontextmanager
async def start(_):
    threading.Thread(target=refresh, daemon=True).start()
    yield


app = FastAPI(title="솔로 크리스마스 API", lifespan=start)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"])


def load(name, hint):
    try:
        return json.loads((sd.HERE / name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HTTPException(503, hint)


_now = {}


def now():
    """실시간 값과 계산 결과 한 벌. realtime.json 이 바뀔 때만 다시 만든다."""
    f = sd.HERE / "realtime.json"
    t = f.stat().st_mtime if f.exists() else 0
    if _now.get("t") != t:
        d = load("realtime.json", "실시간 값을 받는 중입니다. 10초 뒤 다시 시도하세요")
        w, n = engine.World(d["places"]), datetime.now(sd.KST)
        live = w.at(n.date(), n.hour).items
        for r in d["places"]:  # 커플 지수는 어느 주소에서나 PRD 7.2 커플 밀도 한 가지로 통일
            r["couple_index"], r["comfort"] = live[r["place_name"]]["couple_density"], live[r["place_name"]]["comfort"]
            r["date_spot"] = r["place_name"] in engine.spots()
        _now.update(t=t, raw=d, world=w)
    return _now


def rows():
    return now()["raw"]["places"]


@app.get("/", include_in_schema=False)
def page():
    return FileResponse(sd.HERE / "index.html")


@app.get("/raw", summary="realtime.json 전체")
def raw():
    return now()["raw"]


def find(q):
    """이름이 정확히 같은 곳, 없으면 검색어로 시작하고 이름이 짧은 곳부터."""
    R = rows()
    hit = [r for r in R if r["place_name"] == q] or sorted(
        (r for r in R if q.replace(" ", "") in r["place_name"].replace(" ", "")), key=lambda r: (not r["place_name"].startswith(q), len(r["place_name"])))
    if not hit:
        raise HTTPException(404, f"'{q}' 은(는) 실시간 121곳에 없습니다. /places?gu= 로 지역구를 검색하세요")
    return hit[0], [r["place_name"] for r in hit[1:]], R


def soon(r):
    """3시간 안에 혼잡도가 내려가는 첫 시각."""
    return next((n["time"] for n in r["next"][:3] if n["level"] < r["level"]), None)


def busy_from(r):
    """지금은 괜찮지만 3시간 안에 붐비기 시작하는 시각."""
    return next((n["time"] for n in r["next"][:3] if n["level"] >= 3), None) if r["level"] <= 2 else None


def peak(r):
    return max([r["level"]] + [n["level"] for n in r["next"][:3]])


def comment(r):
    if busy_from(r):
        return f"지금은 괜찮지만 {int(busy_from(r)[11:13])}시부터 붐벼요. 일찍 움직이세요."
    if r["level"] >= 3 and soon(r):
        return f"지금은 기 빨려요. {int(soon(r)[11:13])}시부터 한산해질 예정이에요."
    if r["level"] >= 3:
        return "오늘은 기 빨리는 곳이에요. 근처 다른 곳을 추천해요."
    if r["couple_index"] >= 50:
        return "붐비진 않지만 젊은 사람이 많은 편이에요."
    if (r["solo_meal"] or 0) >= 70:
        return "한산하고 식당도 여유로워요. 혼밥하기 좋아요."
    return "혼자 다니기 편한 때예요."


def card(r):
    return {k: r.get(k) for k in ("place_name", "gu", "category", "lat", "lng", "level_name", "people", "couple_index",
                              "solo_meal", "comfort", "male", "female", "young", "ages", "time", "estimated")} | {"comment": comment(r), "calm_from": soon(r), "busy_from": busy_from(r)}


class Concept(str, Enum):
    calm = "calm"; solo_meal = "solo_meal"; female = "female"; male = "male"; young = "young"; local = "local"; soon_calm = "soon_calm"; twenties = "twenties"; thirties = "thirties"


@app.get("/places", summary="순위 리스트: 서울 전체 또는 지역구, 컨셉별")
def places(gu: Optional[str] = Query(None, description="예: 강남구. 비우면 서울 전체"),
           concept: Concept = Query(Concept.calm, description="calm 한산한 / solo_meal 혼밥 / female·male 성비 / young 또래 / local 동네 사람 / soon_calm 곧 한산 / twenties 20대 / thirties 30대"),
           limit: int = Query(20, ge=1, le=121)):
    R = [r for r in rows() if not gu or r["gu"].startswith(gu)]
    if gu and not R:
        raise HTTPException(404, f"'{gu}' 에는 실시간 장소가 없습니다")
    c = concept.value
    if c == "calm":
        R.sort(key=lambda r: (r["level"], r["couple_index"]))
    elif c == "soon_calm":
        R = sorted((r for r in R if soon(r)), key=lambda r: (-r["level"], soon(r)))
    elif c in ("twenties", "thirties"):
        a = "20s" if c == "twenties" else "30s"
        R.sort(key=lambda r: -(r.get("ages") or {}).get(a, 0))
    else:
        k = "resident" if c == "local" else c
        R = sorted((r for r in R if r[k] is not None), key=lambda r: -r[k])
    return {"count": len(R), "places": [card(r) for r in R[:limit]]}


@app.get("/gu", summary="자치구 25곳의 실시간 요약")
def gu_summary():
    """구 안에 있는 실시간 장소만 요약한다. 중랑구는 장소가 없어 places 가 0."""
    by, rank = {}, lambda r: (r["level"], r["couple_index"])
    for r in rows():
        by.setdefault(r["gu"], []).append(r)
    out = []
    for name in sd.GU.values():
        v = by.get(name, [])
        out.append({"gu": name, "places": len(v), "levels": [sum(r["level"] == i for r in v) for i in (1, 2, 3, 4)],
                    "calmest": min(v, key=rank)["place_name"] if v else None, "busiest": max(v, key=rank)["place_name"] if v else None})
    return sorted(out, key=lambda g: -g["places"])


@app.get("/estimate", summary="요일별 과거 데이터 기반 추정치: 인구, 남녀 비율, 나이대")
def estimate(gu: str = Query("서울 전체", description="예: 강남구"), day: str = Query(..., pattern="^[월화수목금토일]$", description="월~일"),
             hour: Optional[int] = Query(None, ge=0, le=23, description="비우면 24시간 전체")):
    d = load("weekday.json", "weekday.json 이 없습니다. python solo_data.py weekday 를 실행하세요")
    name = next((n for n in d["gu"] if n.startswith(gu)), None)
    if not name:
        raise HTTPException(404, f"'{gu}' 은(는) 서울 자치구가 아닙니다")
    H = [{"hour": h, **c} for h, c in enumerate(d["gu"][name][sd.DAYS.index(day)])]
    return {"gu": name, "day": day, "basis": f"{d['from']} ~ {d['to']} 같은 요일 {d['weeks']}번 평균", "hours": H if hour is None else [H[hour]]}


@app.get("/weekday.json", include_in_schema=False)
def weekday_file():
    return FileResponse(sd.HERE / "weekday.json")


@app.get("/analyze", summary="장소 분석: 가고 싶은 곳 하나를 입력")
def analyze(q: str = Query(..., description="예: 홍대, 강남역, 잠실")):
    r, others, R = find(q)
    near = sorted((x for x in R if peak(x) < peak(r)), key=lambda x: sd.km(r, x))[:3]  # 앞으로 3시간까지 더 한산한 곳
    alt = [card(x) | {"km": round(sd.km(r, x), 1)} for x in near]
    return card(r) | {"message": r.get("message"), "resident": r["resident"], "food": r["food"], "forecast_12h": r["next"],
                      "alternatives": alt, "other_matches": others}


def lst(v):
    return v if isinstance(v, list) else []


_traffic = {}


@app.get("/traffic", summary="교통: 지하철 도착, 도로, 통제, 날씨 (장소마다 1분 동안 재사용)")
def traffic(q: str):
    r, _, _ = find(q)
    name = r["place_name"]
    if name in _traffic and time.time() - _traffic[name][0] < 60:  # 공개 주소에서 인증키 호출이 몰리지 않도록
        return _traffic[name][1]
    try:
        d = sd.get("citydata", r, sd.api_key())["CITYDATA"]
    except Exception as e:
        raise HTTPException(502, f"서울시 API 응답 실패: {type(e).__name__}")
    road = (d.get("ROAD_TRAFFIC_STTS") or {}).get("AVG_ROAD_DATA") or {}
    w = (lst(d.get("WEATHER_STTS")) or [{}])[0]
    out = {"place_name": name,
            "subway": [{"station": s["SUB_STN_NM"], "line": s["SUB_STN_LINE"],
                        "arrivals": [{"to": a.get("SUB_ROUTE_NM"), "message": a.get("SUB_ARMG1")} for a in lst(s.get("SUB_DETAIL"))]}
                       for s in lst(d.get("SUB_STTS"))],
            "road": {"status": road.get("ROAD_TRAFFIC_IDX"), "speed_kmh": road.get("ROAD_TRAFFIC_SPD"), "message": road.get("ROAD_MSG")},
            "controls": [{"info": a.get("ACDNT_INFO"), "until": a.get("EXP_CLR_DT")} for a in lst(d.get("ACDNT_CNTRL_STTS"))],
            "bus_stops": len(lst(d.get("BUS_STN_STTS"))),
            "weather": {"temp": w.get("TEMP"), "rain": w.get("PRECPT_TYPE"), "message": w.get("PCP_MSG")}}
    _traffic[name] = (time.time(), out)
    return out


_cache, _lock = {}, threading.Lock()


def daily(service):
    """문화행사, 식당처럼 하루 한 번 바뀌는 목록은 전체를 받아 둔다."""
    today = datetime.now(sd.KST).date().isoformat()
    with _lock:
        if _cache.get(service, ("",))[0] != today:
            key = sd.api_key()
            page = lambda i: sd.get_url(f"http://openapi.seoul.go.kr:8088/{key}/json/{service}/{i}/{i + 999}/")[service]
            first = page(1)
            with ThreadPoolExecutor(4) as ex:
                rest = list(ex.map(page, range(1001, int(first["list_total_count"]) + 1, 1000)))
            _cache[service] = (today, [r for p in [first, *rest] for r in p["row"]])
        return _cache[service][1]


def all_events():
    """날짜 조건 조회는 기간이 긴 전시가 빠져 쓰지 않는다."""
    return [{"title": e["TITLE"], "type": e["CODENAME"], "gu": e["GUNAME"], "place": e["PLACE"], "time": e["PRO_TIME"],
             "start": e["STRTDATE"][:10], "end": e["END_DATE"][:10], "free": e["IS_FREE"] == "무료", "url": e["HMPG_ADDR"],
             "image": e["MAIN_IMG"]} for e in daily("culturalEventInfo")]


def menu_price(menu):
    """메뉴 글에서 3,000원 이상 중 가장 싼 값. 숫자가 없으면 None."""
    won = [int(x.replace(",", "")) for x in re.findall(r"(?<![\d,])\d{1,3}(?:,\d{3})+(?![\d,])", menu or "")]
    return min((x for x in won if 3000 <= x <= 300000), default=None)


@app.get("/restaurants", summary="식당: 메뉴, 가격, 영업시간, 지하철 거리")
def restaurants(q: Optional[str] = Query(None, description="장소 이름. 예: 홍대, 성수"), gu: Optional[str] = None,
                max_price: Optional[int] = Query(None, description="가장 싼 메뉴가 이 값 이하인 곳만. 혼밥은 15000 추천"), limit: int = Query(20, ge=1, le=100)):
    try:
        R = daily("TbVwRestaurants")
    except Exception as e:
        raise HTTPException(502, f"서울시 API 응답 실패: {type(e).__name__}")
    word = ""
    if q:
        place, _, _ = find(q)
        gu, word = place["gu"], q.strip().removesuffix("역")
    out = []
    for r in R:
        addr = re.sub(r"^\d{5}\s*", "", (r["NEW_ADDRESS"] or r["ADDRESS"] or "").strip())
        if r["LANG_CODE_ID"] != "ko" or (gu and not re.search(re.escape(gu), addr)):
            continue
        price, sub = menu_price(r["FD_REPRSNT_MENU"]), (r["SUBWAY_INFO"] or "").strip()
        if max_price and (price is None or price > max_price):
            continue
        out.append({"name": r["POST_SJ"].strip(), "address": addr, "hours": (r["CMMN_USE_TIME"] or "").strip(), "subway": sub,
                    "menu": " / ".join((r["FD_REPRSNT_MENU"] or "").split("\n")).replace("\r", "").strip(" /\t"), "price_from": price,
                    "url": r["POST_URL"], "near": bool(word) and (word in sub or word in addr)})
    out.sort(key=lambda r: (not r["near"], r["price_from"] is None, r["price_from"] or 0))
    return {"count": len(out), "gu": gu, "near_count": sum(r["near"] for r in out), "restaurants": out[:limit]}


@app.get("/events", summary="문화생활: 그날 열리는 행사")
def events(day: date = Query(date(2026, 12, 24)), gu: Optional[str] = None, free: bool = False, limit: int = Query(20, ge=1, le=200)):
    try:
        E = all_events()
    except Exception as e:
        raise HTTPException(502, f"서울시 API 응답 실패: {type(e).__name__}")
    d = day.isoformat()
    hit = [e for e in E if e["start"] <= d <= e["end"] and (not gu or (e["gu"] or "").startswith(gu)) and (e["free"] or not free)]
    hit.sort(key=lambda e: (e["end"] > e["start"][:4] + "-12-31", e["start"] != d, e["end"]))  # 그날 행사 먼저, 상설은 뒤로
    return {"count": len(hit), "events": hit[:limit]}


@app.get("/course", summary="이후 코스: 2시간 간격으로 가까운 한산한 곳")
def course(q: str, stops: int = Query(2, ge=1, le=4)):
    here, _, R = find(q)
    out, used, now = [], {here["place_name"]}, here
    for i in range(1, stops + 1):
        j = min(i * 2, len(here["next"])) - 1  # 2시간 뒤, 4시간 뒤 예측을 사용
        c = [r for r in R if r["place_name"] not in used and 0.4 <= sd.km(now, r) <= 4 and len(r["next"]) > j and r["category"] != "인구밀집지역"]  # 환승역은 놀 곳이 아니라 제외
        if not c:
            break
        n = min(c, key=lambda r: (r["next"][j]["level"], sd.km(now, r)))
        out.append({"time": n["next"][j]["time"], "place_name": n["place_name"], "gu": n["gu"], "category": n["category"],
                    "lat": n["lat"], "lng": n["lng"], "expected_level": n["next"][j]["level"], "km_from_prev": round(sd.km(now, n), 1)})
        used.add(n["place_name"]); now = n
    return {"from": here["place_name"], "stops": out}


# ---------- 날짜를 고르는 화면: 판정, 순위, 추천, 지도 ----------
XMAS = date(2026, 12, 25)
Day = Query(XMAS, alias="date", description="오늘 ~ 2027-01-31")
Hour = Query(17, ge=0, le=23, description="화면은 8·11·14·17·20·23시를 사용")


class Purpose(str, Enum):
    meal = "meal"; walk = "walk"; cafe = "cafe"; meet = "meet"
    food = "food"; activity = "activity"; culture = "culture"; meet_fast = "meet_fast"; meet_slow = "meet_slow"; any = "any"  # 앱(Team1-MVP)의 값


APP_PURPOSE = {"food": "meal", "activity": "walk", "any": "walk", "culture": "cafe", "meet_fast": "meet", "meet_slow": "meet"}


class Tolerance(str, Enum):
    any = "any"; some = "some"; none = "none"


class Age(str, Enum):
    a10 = "10"; a20 = "20"; a30 = "30"; a40 = "40"; a50 = "50"; a60 = "60"


class Sex(str, Enum):
    M = "M"; F = "F"; N = "N"


class Tag(str, Enum):
    exhibition = "exhibition"; movie = "movie"; cafe = "cafe"; walk = "walk"; shopping = "shopping"; food = "food"


Chip = Enum("Chip", {k: k for k in engine.CHIPS}, type=str)


def world(d):
    if not datetime.now(sd.KST).date() <= d <= engine.LAST:
        raise HTTPException(422, f"date 는 오늘부터 {engine.LAST} 까지입니다")
    return now()["world"]


@app.get("/judge", summary="가도 되나? 장소 한 곳의 판정과 결과 화면 전체")
def judge(q: str = Query(..., description="장소. 예: 성수, 홍대 관광특구"), day: date = Day, hour: int = Hour,
          purpose: Purpose = Query(Purpose.walk, description="meal·food 혼밥 / walk·activity·any 구경·산책 / cafe·culture 카페·전시 / meet·meet_fast·meet_slow 인연"),
          tolerance: Tolerance = Query(Tolerance.some, description="any 상관없어요 / some 적당히만 / none 한 쌍도 보기 싫어요"),
          age: Age = Age.a20, sex: Sex = Sex.N):
    w, (r, others, _) = world(day), find(q)
    return engine.judge(w, r["place_name"], day, hour, APP_PURPOSE.get(purpose.value, purpose.value), tolerance.value, age.value, sex.value) | {"other_matches": others}


@app.get("/ranking", summary="순위 칩 6개")
def ranking(chip: Chip = Query(Chip.shelter, description=" / ".join(f"{k} {v}" for k, v in engine.CHIPS.items())), day: date = Day, hour: int = Hour,
            sex: Sex = Query(Sex.N, description="사용자 성별. meet, kyobo 의 이성 비율에 사용"), limit: int = Query(10, ge=1, le=121)):
    return engine.ranking(world(day), chip.value, day, hour, sex.value, limit)


@app.get("/app-data", summary="앱이 켜질 때 받는 121곳 최신 실측 (Team1-MVP data.json 형식)")
def app_data():
    """m/f 남녀 %, a 10대~60대 이상 %, res 거주자 %, rsb 업종별 [이름, 건수, 금액], today [시각 자리, 인구, 혼잡 단계]. 시각 자리는 시+1"""
    R, out = rows(), {}
    today = max(r["time"] for r in R)[:10]
    for r in R:
        a = list(r["ages"].values())
        line = [(r["time"], r["people"][1], r["level"])] + [(n["time"], n["people"][1], n["level"]) for n in r["next"]]
        out[r["place_name"]] = {"m": r["male"], "f": r["female"], "a": a[1:6] + [round(a[6] + a[7], 1)], "res": r["resident"],
                                "rsb": sorted(([k, c, w] for k, (c, w) in (r.get("pay") or {}).items()), key=lambda x: -x[1]) or None,
                                "today": [[int(t[11:13]) + 1, p, l] for t, p, l in line if t[:10] == today]}
    return {"date": today, "as_of": max(r["time"] for r in R)[5:], "places": out}


@app.get("/kyobo", summary="교보문고 15개 지점 일대의 오늘 성비, 나이대, 혼잡도")
def kyobo(day: Optional[date] = Query(None, alias="date", description="생략하면 오늘"), hour: Optional[int] = Query(None, ge=0, le=23, description="생략하면 지금"), sex: Sex = Sex.N):
    n = datetime.now(sd.KST)
    day = day or n.date()
    return engine.kyobo(world(day), day, n.hour if hour is None else hour, sex.value)


@app.get("/recommend", summary="추천 장소 카드 1곳")
def recommend(day: date = Day, hour: int = Hour, age: Age = Age.a20, interest: list[Tag] = Query([], description="여러 개 가능. interest=walk&interest=cafe")):
    return engine.recommend(world(day), day, hour, age.value, [t.value for t in interest])


@app.get("/map", summary="지도: 그 날짜·시각의 121곳 혼잡도, 커플 밀도, 쾌적 점수")
def day_map(day: date = Day, hour: int = Hour):
    return {"date": f"{day}", "hour": hour, "places": [engine.brief(x) | {"male": round(100 - x["female"], 1), "female": x["female"], "young": x["young"]}
                                                      for x in world(day).at(day, hour).items.values()]}
