"""날짜·시간을 받아 장소의 상태를 만들고 PRD 5장의 판정·순위·추천을 낸다.

값의 종류: 실측(서울시 현재 값) / 예측(서울시 12시간 예측) / 추정(dates.json 으로 우리가 계산)
"""
import csv
import json
from datetime import date, datetime, timedelta
from functools import lru_cache

import score as sc
import solo_data as sd
from history import NEAR

SLOTS = (8, 11, 14, 17, 20, 23)
AGE = {"10": 1, "20": 2, "30": 3, "40": 4, "50": 5, "60": 6}
LAST = date(2027, 1, 31)
SOUTH = {"강남구", "강동구", "강서구", "관악구", "구로구", "금천구", "동작구", "서초구", "송파구", "양천구", "영등포구"}
TAGS = {"공원": ["walk"], "고궁·문화유산": ["walk", "exhibition"], "발달상권": ["shopping", "food", "cafe"], "관광특구": ["shopping", "food", "cafe"], "인구밀집지역": []}
THEME = {"트렌디한 핫플 & 거리": ["shopping", "food", "cafe"], "한강·공원·야경": ["walk"], "고궁·한옥·감성 산책": ["walk"], "전시·공연·실내 복합": ["exhibition"]}
KYOBO = [("광화문점", "광화문·덕수궁", 9.5, 22), ("합정점", "합정역", 10.5, 22), ("천호점", "천호역", 11, 21.5), ("목동점", "오목교역·목동운동장", 10.5, 21.5),
         ("가든파이브점", "장지역", 10.5, 21), ("잠실점", "잠실역", 9.5, 22), ("건대스타시티점", "건대입구역", 10, 22), ("동대문점", "DDP(동대문디자인플라자)", 10.5, 21.5),
         ("수유점", "수유역", 10.5, 21.5), ("영등포점", "영등포 타임스퀘어", 10.5, 22), ("여행서점(ODYSSEY:K)", "광화문광장", 10.5, 18), ("강남점", "신논현역·논현역", 9.5, 22),
         ("청량리점", "청량리 제기동 일대 전통시장", 10.5, 20.5), ("이화여대점", "신촌·이대역", 10, 19), ("원그로브점", "서울식물원·마곡나루역", 10.5, 22)]

KYOBO_KM = {"광화문점": 0.06, "합정점": 0.09, "천호점": 0.14, "목동점": 0.17, "가든파이브점": 0.18, "잠실점": 0.27, "건대스타시티점": 0.29, "동대문점": 0.3, "수유점": 0.3, "영등포점": 0.3, "여행서점(ODYSSEY:K)": 0.4, "강남점": 0.49, "청량리점": 0.68, "이화여대점": 0.84, "원그로브점": 0.88}  # 장소 중심에서 지점까지 직선거리, PRD 5.4.3


@lru_cache(1)
def book():
    return json.loads((sd.HERE / "dates.json").read_text(encoding="utf-8"))


@lru_cache(1)
def spots():
    """데이트 명소 {장소: (점수, 활동 태그)}. 사람이 지정한 표이며 weight 열을 넣으면 0.5 처럼 낮출 수 있다."""
    with open(sd.HERE / "seoul_date_places_30.csv", encoding="utf-8-sig") as f:
        out = {r["place_name"]: (float(r.get("weight") or 1), THEME[r["date_theme"]]) for r in csv.DictReader(f)}
    wrong = set(out) - {p["place_name"] for p in sd.places()}
    assert not wrong, f"121곳에 없는 이름: {wrong}"
    return out


def past(r, d, h):
    """dates.json 의 그날 그 시각 값"""
    md = f"{d:%m%d}"
    key = md if md in ("1224", "1225", "1231") else "6" if md == "0101" else str(d.weekday())
    return book()["dong"][r["dong_code"] or NEAR[r["place_name"]]][key][h]


def mid(p):
    return (p[0] + p[1]) / 2


def calibrate(rows):
    """장소마다 (1) 동 인구를 장소 인구로 바꾸는 배율 (2) 혼잡도가 바뀌는 인구 (3) 장소와 동의 성비·나이 차이를 구한다.
    서울시가 준 현재 값과 12시간 예측, 즉 (인구, 단계) 13쌍에서 얻는다."""
    pairs, cal = {}, {}
    for r in rows:
        t0 = datetime.fromisoformat(r["time"])
        pts = [(t0, mid(r["people"]), r["level"])] + [(datetime.fromisoformat(n["time"]), mid(n["people"]), n["level"]) for n in r["next"]]
        s = sorted(p / past(r, t.date(), t.hour)[0] for t, p, _ in pts)[len(pts) // 2]
        pairs[r["place_name"]] = [(p, l) for _, p, l in pts]
        c = past(r, t0.date(), t0.hour)
        cal[r["place_name"]] = {"scale": s, "female": r["female"] - c[1], "ages": [a - b for a, b in zip(r["ages"].values(), c[2:10])]}
    known, step = {}, {2: [], 3: [], 4: []}
    for n, ps in pairs.items():
        T = {}
        for L in (2, 3, 4):
            lo, hi = [p for p, l in ps if l < L], [p for p, l in ps if l >= L]
            if lo and hi:
                T[L] = (max(lo) + min(hi)) / 2
        known[n] = T
        if 2 in T:
            step[2].append(T[2] / sorted(p for p, _ in ps)[len(ps) // 2])
        for L in (3, 4):
            if L in T and L - 1 in T:
                step[L].append(T[L] / T[L - 1])
    med = lambda v, d: sorted(v)[len(v) // 2] if v else d
    g = {2: med(step[2], 1.1), 3: max(1.05, med(step[3], 1.2)), 4: max(1.05, med(step[4], 1.2))}
    for n, ps in pairs.items():
        T, top, half = known[n], {L: max((p for p, l in ps if l < L), default=0) for L in (2, 3, 4)}, sorted(p for p, _ in ps)[len(ps) // 2]
        low = {L: min((p for p, l in ps if l >= L), default=None) for L in (2, 3, 4)}
        t2 = T.get(2) or (low[2] * 0.95 if low[2] else max(top[2] * 1.02, half * g[2]))
        t3 = T.get(3) or (low[3] * 0.95 if low[3] else max(top[3] * 1.02, t2 * g[3]))
        t4 = T.get(4) or (low[4] * 0.95 if low[4] else max(top[4] * 1.02, t3 * g[4]))
        T, (p0, l0) = {2: t2, 3: t3, 4: t4}, ps[0]
        if l0 >= 2:  # 서울시 예측은 같은 인구를 실측보다 낮은 단계로 주기도 한다(명동). 그때는 실측을 따른다
            T[l0] = min(T[l0], p0 * 0.95)
            for L in range(l0 - 1, 1, -1):
                T[L] = min(T[L], T[L + 1] / g[L + 1])
        cal[n]["T"] = [round(t) for t in T.values()]
    for r in rows:
        cal[r["place_name"]].update(pay=r.get("pay") or {}, resident=r["resident"], time=r["time"])
    return cal


@lru_cache(1)
def calib():
    """추정에 쓰는 장소별 기준. 실시간 값이 바뀌어도 크리스마스 추정이 흔들리지 않게 한 시점으로 고정해 둔다."""
    return json.loads((sd.HERE / "calib.json").read_text(encoding="utf-8"))


class Day:
    """한 날짜·시각의 121곳 상태"""
    def __init__(self, rows, cal, d, h):
        self.d, self.h, now = d, h, datetime.now(sd.KST)
        self.items = {}
        for r in rows:
            c, v = cal[r["place_name"]], past(r, d, h)
            ages = [max(0, a + b) for a, b in zip(v[2:10], c["ages"])]
            t = sum(ages) or 1
            x = {"place_name": r["place_name"], "gu": r["gu"], "category": r["category"], "lat": r["lat"], "lng": r["lng"],
                 "people": [round(v[0] * c["scale"], -2)] * 2, "kind": "추정", "surge": v[12] if len(v) > 12 else None,
                 "female": round(min(90, max(10, v[1] + c["female"])), 1), "ages": [round(100 * a / t, 1) for a in ages], "share_kind": "추정"}
            p = x["people"][0]
            x["people"] = [int(p * 0.95), int(p * 1.05)]
            x["level"] = 1 + sum(p >= k for k in c["T"])
            stamp = f"{d} {h:02}:00"
            if d == now.date() and h == now.hour:
                x.update(people=r["people"], level=r["level"], kind="실측")
            else:
                f = next((n for n in r["next"] if n["time"] == stamp), None)
                if f:
                    x.update(people=f["people"], level=f["level"], kind="예측")
            src = c if x["kind"] == "추정" else r
            if x["kind"] != "추정":
                x.update(female=r["female"], ages=list(r["ages"].values()), share_kind="실측", surge=None)
            x.update(level_name=("여유", "보통", "약간 붐빔", "붐빔")[x["level"] - 1], young=round(x["ages"][2] + x["ages"][3], 1),
                     visitor=round(100 - src["resident"], 1), pay=src.get("pay") or {}, share_time=src["time"])
            x["date_pay"] = sc.date_pay(x["pay"])
            self.items[r["place_name"]] = x
        L = list(self.items.values())
        for x, b in zip(L, sc.couple_base(L, {n: w for n, (w, _) in spots().items()})):
            x["couple_density"] = sc.density(b, x["level"])
            x["comfort"] = sc.comfort(x["couple_density"], x["level"])
        for i, x in enumerate(sorted(L, key=lambda x: -x["couple_density"])):
            x["couple_rank"] = i + 1

    def open(self, x):
        """이용 가능 시간(제안값): 고궁 9~16시, 공원 7~17시. 한강공원은 제한 없음"""
        return 9 <= self.h < 17 if x["category"] == "고궁·문화유산" else 7 <= self.h < 18 or "한강" in x["place_name"] if x["category"] == "공원" else True


class World:
    """실시간 값 한 벌. 새로 받을 때마다 다시 만든다."""
    def __init__(self, rows):
        self.rows = rows
        self.cal = calib()
        self.days = {}

    def at(self, d, h):
        if (d, h) not in self.days:
            self.days[d, h] = Day(self.rows, self.cal, d, h)
        return self.days[d, h]


def river(a, b):
    return (a["gu"] in SOUTH) != (b["gu"] in SOUTH)


def visit(x):
    """일부러 갈 만한 곳: 데이트 명소이거나 역 주변이 아닌 곳"""
    return x["place_name"] in spots() or x["category"] != "인구밀집지역"


def tags(x):
    return set(TAGS[x["category"]]) | set(spots().get(x["place_name"], (0, ()))[1])


def instead(day, x, n=2):
    """7.6 대신 여기"""
    c = [(y, sd.km(x, y)) for y in day.items.values() if y is not x]
    c = [(y, k) for y, k in c if k <= 3 and day.open(y) and y["level"] <= 2 and y["couple_density"] < x["couple_density"] - 10 and not river(x, y)]
    c.sort(key=lambda t: (not visit(t[0]), -(t[0]["comfort"] - 5 * t[1])))
    return [{**brief(y), "km": round(k, 1)} for y, k in c[:n]]


def brief(x):
    return {k: x[k] for k in ("place_name", "gu", "category", "lat", "lng", "level", "level_name", "kind", "people", "couple_density", "comfort")} | {"date_spot": x["place_name"] in spots()}


def course(w, d, h, x):
    """5.2.8 이후 코스: 3시간 뒤, 6시간 뒤"""
    out, here, used = [], x, {x["place_name"]}
    for step in (3, 6):
        t = datetime(d.year, d.month, d.day, h) + timedelta(hours=step)
        if t.date() > LAST:
            break
        day = w.at(t.date(), t.hour)
        c = [y for y in day.items.values() if y["place_name"] not in used and 0.3 <= sd.km(here, y) <= 2.5 and not river(here, y) and day.open(y) and y["level"] <= 2]
        if not c:
            break
        y = max(c, key=lambda y: (visit(y), y["comfort"]))
        out.append({**brief(y), "date": f"{t:%Y-%m-%d}", "hour": t.hour, "km": round(sd.km(here, y), 1)})
        used.add(y["place_name"]); here = y
    return out


def josa(w, a, b):
    return w + (a if (ord(w[-1]) - 44032) % 28 > 0 and "가" <= w[-1] <= "힣" else b)


def judge(w, name, d, h, purpose="walk", tolerance="some", age="20", sex="N"):
    day = w.at(d, h)
    x, ww = day.items[name], sc.TOLERANCE[tolerance]
    if purpose == "cafe":
        ww = max(0, ww - 0.2)  # 카페·전시는 혼잡을 더 본다

    def point(hh):
        y = w.at(d, hh).items[name]
        return sc.comfort(y["couple_density"], y["level"], ww), y
    now, prev, nxt = point(h)[0], point(h - 3)[0] if h >= 3 else None, point(h + 3)[0] if h <= 20 else None
    step, text, side = sc.verdict(now, prev, nxt)
    better = {"after": h + 3, "before": h - 3}.get(side)
    meal, share = sc.solo_meal(x["pay"]), x["ages"][AGE[age]] + (x["ages"][7] if age == "60" else 0)
    meet = sc.meet(x["female"], share, sex)
    note = None
    if purpose == "meal" and meal and meal["grade"] == "어려움" and step < 4:
        step, text, note = step + 1, ("", "시간만 바꾸세요", "각오하고 가세요", "오늘은 피하세요")[step], "혼밥이 어려운 곳이라 판정을 낮춤"
        better = better if step == 2 else None
        if step == 2 and not better:
            step, text = 3, "각오하고 가세요"
    if purpose == "meet":
        rank = 1 + sum(sc.meet(y["female"], y["ages"][AGE[age]] + (y["ages"][7] if age == "60" else 0), sex) > meet for y in day.items.values())
        step, text, better = (1, "노려볼 만해요", None) if rank <= 30 else (2, "나쁘지 않아요", None) if rank <= 60 else (3, "또래가 적어요", None)
    soft = x["kind"] != "실측"
    crowd = {1: "한산", 2: "보통", 3: "조금 붐빔", 4: "많이 붐빔"}[x["level"]]
    why = f"{h}시 {josa(name, '은', '는')} 혼잡도 {crowd}, 커플 밀도 {x['couple_density']}점{'으로 보여요' if soft else '이에요'}."
    if better is not None:
        why += f" {better}시로 바꾸면 쾌적 점수가 {now}점에서 {point(better)[0]}점으로 올라요."
    line = [{"hour": s, "level": y["level"], "level_name": y["level_name"], "people": y["people"], "comfort": p, "kind": y["kind"]} for s in SLOTS for p, y in [point(s)]]
    order = {"meal": ["solo_meal", "restaurants", "couple", "crowd", "timeline", "instead", "people"], "walk": ["couple", "crowd", "timeline", "instead", "solo_meal", "people"],
             "cafe": ["crowd", "timeline", "couple", "instead", "solo_meal", "people"], "meet": ["people", "crowd", "timeline", "couple", "instead", "solo_meal"]}[purpose]
    if step == 4:
        order = ["instead"] + [o for o in order if o != "instead"]
    return {"place": {k: x[k] for k in ("place_name", "gu", "category", "lat", "lng")}, "date": f"{d}", "hour": h,
            "verdict": {"step": step, "text": text, "comfort": now, "reason": why, "reason_source": "문구 틀", "better_hour": better, "note": note},
            "couple": {"density": x["couple_density"], "rank": x["couple_rank"], "of": len(day.items), "young": x["young"], "date_pay": x["date_pay"] and round(x["date_pay"]), "visitor": x["visitor"], "date_spot": name in spots(), "kind": "추정"},
            "crowd": {"level": x["level"], "level_name": x["level_name"], "people": x["people"], "surge": x["surge"], "kind": x["kind"]},
            "timeline": line,
            "people": {"male": round(100 - x["female"], 1), "female": x["female"], "my_age": age, "my_age_share": round(share, 1), "meet_score": meet,
                       "ages": dict(zip(("0-9", "10s", "20s", "30s", "40s", "50s", "60s", "70+"), x["ages"])), "kind": x["share_kind"]},
            "solo_meal": meal and {**meal, "kind": "실측", "basis": "지금 결제 건수 기준"},
            "instead": instead(day, x), "course": course(w, d, h, x), "block_order": order, "realtime_at": x["share_time"]}


CHIPS = {"shelter": "솔로 대피소", "calm": "기 안 빨리는 곳", "meet": "인연 명당", "solo_meal": "혼밥 눈치 제로", "hidden": "의외로 한산한 명소", "kyobo": "오늘의 교보문고"}


def ranking(w, chip, d, h, sex="N", limit=10):
    day = w.at(d, h)
    L = [x for x in day.items.values() if day.open(x)]
    young = lambda x: sc.meet(x["female"], x["young"], sex)
    if chip == "kyobo":
        out = [{**brief(day.items[p]), "branch": b, "area": f"{p} 일대 기준", "score": young(day.items[p]), "male": round(100 - day.items[p]["female"], 1), "female": day.items[p]["female"],
                "young": day.items[p]["young"], "open": o <= h < c, "closes": f"{int(c)}:{'30' if c % 1 else '00'}"} for b, p, o, c in KYOBO]
        out.sort(key=lambda r: (not r["open"], -r["score"]))
    else:
        if chip == "shelter":
            L = sorted(L, key=lambda x: (x["level"] > 2, -x["comfort"])); s = lambda x: x["comfort"]
        elif chip == "calm":
            L = sorted(filter(visit, L), key=lambda x: (x["level"], x["couple_density"])); s = lambda x: x["comfort"]
        elif chip == "meet":
            L = sorted(L, key=lambda x: (x["level"] == 1, -young(x))); s = young
        elif chip == "solo_meal":  # 결제가 30건도 안 되면 비중이 크게 흔들려 뺀다
            m = {x["place_name"]: sc.solo_meal(x["pay"]) for x in L}
            L = sorted((x for x in L if m[x["place_name"]] and m[x["place_name"]]["count"] >= 30), key=lambda x: (-m[x["place_name"]]["share"], x["level"])); s = lambda x: m[x["place_name"]]["share"]
        else:  # 명소 30곳 가운데 그 시각에 한산한 곳
            L = sorted((x for x in L if x["place_name"] in spots() and x["level"] <= 2), key=lambda x: (x["level"], -x["visitor"])); s = lambda x: x["visitor"]
        say = {"shelter": lambda x: f"커플 밀도 {x['couple_density']}점, 혼자 있기 편해요.", "calm": lambda x: f"혼잡도 {x['level_name']}, 기 빨릴 걱정이 적어요.",
               "meet": lambda x: f"20·30대 {x['young']}%, 남 {100 - x['female']:.0f} : 여 {x['female']:.0f}.", "solo_meal": lambda x: f"결제 {s(x)}%가 혼자 먹기 쉬운 업종이에요.",
               "hidden": lambda x: f"방문객이 {x['visitor']:.0f}%인 곳인데 이 시간엔 {x['level_name']}."}[chip]
        out = [{**brief(x), "score": s(x), "line": say(x)} for x in L]
    return {"chip": chip, "name": CHIPS[chip], "date": f"{d}", "hour": h, "count": len(out), "places": [{"rank": i + 1, **r} for i, r in enumerate(out[:limit])]}


def kyobo(w, d, h, sex="N"):
    """교보문고 15개 지점 일대의 성비, 나이대, 혼잡도와 문 닫을 때까지의 혼잡도"""
    clock = {b: (o, c) for b, _, o, c in KYOBO}
    hhmm = lambda t: f"{int(t)}:{'30' if t % 1 else '00'}"
    out = []
    for r in ranking(w, "kyobo", d, h, sex, 15)["places"]:
        x, (o, c) = w.at(d, h).items[r["place_name"]], clock[r["branch"]]
        line = [w.at(d, t).items[r["place_name"]] | {"hour": t} for t in range(h if r["open"] else int(o), int(c + 0.5)) if t >= h]
        out.append(r | {"opens": hhmm(o), "km": KYOBO_KM[r["branch"]], "ages": dict(zip(("0-9", "10s", "20s", "30s", "40s", "50s", "60s", "70+"), x["ages"])),
                        "ratio_kind": x["share_kind"], "measured_at": x["share_time"],
                        "crowd_line": [{"hour": y["hour"], "level": y["level"], "level_name": y["level_name"], "kind": y["kind"]} for y in line]})
    return {"date": f"{d}", "hour": h, "notice": "매장 안이 아니라 지점이 있는 일대의 값이에요", "excluded": ["서울대점", "은평점"], "count": len(out), "branches": out}


def recommend(w, d, h, age="20", interests=()):
    """7.8 추천 장소 한 곳"""
    day = w.at(d, h)
    pts = lambda x: x["comfort"] + 10 * any(t in tags(x) for t in interests)
    key = lambda x: (pts(x), x["ages"][AGE[age]])
    L = [x for x in day.items.values() if day.open(x) and visit(x)]
    x = max([x for x in L if x["level"] <= 2] or L, key=key)
    hit = [t for t in interests if t in tags(x)]
    v = judge(w, x["place_name"], d, h, age=age)["verdict"]
    return {**brief(x), "date": f"{d}", "hour": h, "matched": hit, "verdict": v, "reason": v["reason"], "reason_source": "문구 틀"}


if __name__ == "__main__":  # python engine.py : 지금 realtime.json 으로 기준을 다시 고정
    sd.save("calib.json", calibrate(json.loads((sd.HERE / "realtime.json").read_text(encoding="utf-8"))["places"]), None)
