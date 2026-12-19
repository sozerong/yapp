"""솔로 크리스마스 데이터 생성기. 표준 라이브러리만 사용.

python solo_data.py live                 -> realtime.json  (121곳 실시간, 5분마다 실행)
python solo_data.py forecast 202512.zip  -> forecast.json  (작년 크리스마스 기반 예보)
python solo_data.py weekday               -> weekday.json   (최근 4주 요일별 추정치)
python solo_data.py test                 -> 계산 검사

키는 같은 폴더의 .env 에 SEOUL_API_KEY=... 로 둔다. 커밋하지 않는다.
"""
import csv, io, json, math, os, statistics, sys, time, urllib.error, urllib.parse, urllib.request, zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent
KST = timezone(timedelta(hours=9))  # 서버가 어느 나라에 있어도 한국 시각으로 기록
LEVEL = {"여유": 1, "보통": 2, "약간 붐빔": 3, "붐빔": 4}
AGES = ["20", "25", "30", "35"]
PAY = {"한산한": 1, "보통": 2, "바쁜": 3, "분주한": 4}
FOOD = {"한식", "일식/중식/양식", "제과/커피/패스트푸드", "기타요식"}
SEOUL_YOUNG = 0.327  # 서울 20~39세 비중, 2026-07-31 19시 생활인구


def places():
    with open(HERE / "seoul_places_121.csv", encoding="utf-8-sig") as f:
        return [{**r, "lat": float(r["lat"]), "lng": float(r["lng"])} for r in csv.DictReader(f)]


def save(name, data, indent=1):
    tmp = HERE / (name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=indent, separators=None if indent else (",", ":")), encoding="utf-8")
    os.replace(tmp, HERE / name)  # 쓰는 중인 파일을 서버가 읽지 않도록 교체


def km(a, b):
    return math.hypot((a["lat"] - b["lat"]) * 111, (a["lng"] - b["lng"]) * 88)


def alternatives(p, rows, key, n=3):
    """더 한산한 곳을 가까운 순으로."""
    c = [q for q in rows if q["place_name"] != p["place_name"] and q[key] < p[key]]
    return [q["place_name"] for q in sorted(c, key=lambda q: km(p, q))[:n]]


# ---------- 실시간 ----------
def parse_live(place, d):
    young = float(d["PPLTN_RATE_20"]) + float(d["PPLTN_RATE_30"])
    level = LEVEL[d["AREA_CONGEST_LVL"]]
    lq = young / 100 / SEOUL_YOUNG
    return {
        **place,
        "level": level, "level_name": d["AREA_CONGEST_LVL"],
        "people": [int(d["AREA_PPLTN_MIN"]), int(d["AREA_PPLTN_MAX"])],
        "male": float(d["MALE_PPLTN_RATE"]), "female": float(d["FEMALE_PPLTN_RATE"]),
        "ages": {"0-9" if a == 0 else "70+" if a == 70 else f"{a}s": float(d[f"PPLTN_RATE_{a}"]) for a in range(0, 80, 10)},
        "young": round(young, 1), "resident": float(d["RESNT_PPLTN_RATE"]),
        "message": d["AREA_CONGEST_MSG"].strip(), "estimated": d["REPLACE_YN"] == "Y",  # Y: 서울시가 채워 넣은 대체값
        "crowd_raw": round(level * lq, 3), "time": d["PPLTN_TIME"],
        "next": [{"time": f["FCST_TIME"], "level": LEVEL[f["FCST_CONGEST_LVL"]],
                  "people": [int(f["FCST_PPLTN_MIN"]), int(f["FCST_PPLTN_MAX"])]}
                 for f in d.get("FCST_PPLTN") or []],
    }


def solo_meal(shop, level):
    """혼밥 적합도 0~100. 식당 결제 수준과 혼잡도(각 4단계)를 같은 비중으로 본다. 상권 값이 없는 곳은 None."""
    food = [c for c in (shop or {}).get("CMRCL_RSB") or [] if c["RSB_MID_CTGR"] in FOOD and c["RSB_PAYMENT_LVL"] in PAY]
    if not food:
        return {"solo_meal": None, "food": []}
    busy = sum(PAY[c["RSB_PAYMENT_LVL"]] for c in food) / len(food)
    return {"solo_meal": round(100 * (8 - busy - level) / 6),
            "food": [{"type": c["RSB_MID_CTGR"], "busy": c["RSB_PAYMENT_LVL"]} for c in food]}


def get(service, place, key):
    return get_url(f"http://openapi.seoul.go.kr:8088/{key}/json/{service}/1/5/" + urllib.parse.quote(place["place_name"], safe=""))


def get_url(url):
    for wait in (0.5, 1.5, None):  # 연결이 가끔 끊겨 최대 3번 시도
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                return json.loads(r.read())
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if wait is None:
                raise
            time.sleep(wait)


def fetch(place, key):
    try:
        row = parse_live(place, get("citydata_ppltn", place, key)["SeoulRtd.citydata_ppltn"][0])
    except Exception as e:  # 한 곳이 실패해도 나머지는 저장한다. 키가 든 주소는 찍지 않는다.
        print(f"실패 {place['place_name']}: {type(e).__name__}", file=sys.stderr)
        return None
    try:
        shop = get("citydata_cmrcl", place, key).get("LIVE_CMRCL_STTS")  # 121곳 중 약 80곳만 제공
    except Exception as e:
        print(f"상권 실패 {place['place_name']}: {type(e).__name__}", file=sys.stderr)
        shop = None
    return {**row, **solo_meal(shop, row["level"])}


def api_key():
    env = HERE / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if v:
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))
    return os.environ.get("SEOUL_API_KEY") or sys.exit(".env 에 SEOUL_API_KEY 를 넣으세요")


def live():
    key = api_key()
    with ThreadPoolExecutor(5) as ex:
        rows = [r for r in ex.map(lambda p: fetch(p, key), places()) if r]
    if not rows:
        sys.exit("받은 값이 없어 기존 realtime.json 을 그대로 둡니다")
    top = 4 * 1.8  # 100점 기준: 붐빔(4) x 홍대 수준의 20·30대 비중(서울 평균의 1.8배)
    for r in rows:
        r["couple_index"] = min(100, round(100 * r.pop("crowd_raw") / top))
    fresh = len(rows)
    old = HERE / "realtime.json"
    if old.exists():  # 이번에 못 받은 곳은 직전 값을 둔다. time 으로 언제 값인지 구분
        got = {r["place_name"] for r in rows}
        rows += [r for r in json.loads(old.read_text(encoding="utf-8"))["places"] if r["place_name"] not in got]
    for r in rows:
        r["alternatives"] = alternatives(r, rows, "level")
    save("realtime.json", {"updated": datetime.now(KST).isoformat(timespec="seconds"), "count": len(rows), "places": rows})
    print(f"새로 받음 {fresh}/121곳, 저장 {len(rows)}곳")


# ---------- 요일별 추정치 ----------
GU = {"11110": "종로구", "11140": "중구", "11170": "용산구", "11200": "성동구", "11215": "광진구",
      "11230": "동대문구", "11260": "중랑구", "11290": "성북구", "11305": "강북구", "11320": "도봉구",
      "11350": "노원구", "11380": "은평구", "11410": "서대문구", "11440": "마포구", "11470": "양천구",
      "11500": "강서구", "11530": "구로구", "11545": "금천구", "11560": "영등포구", "11590": "동작구",
      "11620": "관악구", "11650": "서초구", "11680": "강남구", "11710": "송파구", "11740": "강동구"}


DAYS = "월화수목금토일"


def gu_stats(rows, days=1):
    """행정동 427곳의 생활인구를 서울 전체와 자치구 25곳으로 합친다. days일치를 함께 넣으면 하루 평균."""
    acc = defaultdict(lambda: defaultdict(float))
    for r in rows:
        for g in (acc[r["H_DNG_CD"].strip()[:5]], acc["seoul"]):
            for c, v in r.items():
                if c[0] in "MF" and c[1:].isdigit() and v != "*":
                    g[c[0]] += float(v)
                    g[int(c[1:]) // 10] += float(v)
            g["pop"] += float(r["SPOP"])
    out = {}
    for code, name in [("seoul", "서울 전체")] + list(GU.items()):
        g = acc.get(code)
        if g:
            t, female = sum(g[d] for d in range(8)) or 1, round(100 * g["F"] / (g["M"] + g["F"] or 1), 1)
            out[name] = {"people": round(g["pop"] / days), "male": round(100 - female, 1), "female": female,
                         "ages": {"0-9" if d == 0 else "70+" if d == 7 else f"{d}0s": round(100 * g[d] / t, 1) for d in range(8)}}
    return out


def weekday(weeks=4):
    """최근 4주 생활인구를 요일 x 시각으로 평균 내 weekday.json 으로 저장. 새 값이 필요할 때 한 번 실행."""
    base = f"http://openapi.seoul.go.kr:8088/{api_key()}/json/Spop250mLocalResdDong/"
    last = datetime.now(KST).date() - timedelta(days=3)
    while "Spop250mLocalResdDong" not in get_url(f"{base}1/1/{last:%Y%m%d}"):  # 생활인구는 5일쯤 늦게 나온다
        last -= timedelta(days=1)
    slot = defaultdict(list)
    jobs = [(last - timedelta(days=i), h) for i in range(7 * weeks) for h in range(24)]

    def one(job):
        d, h = job
        row = get_url(f"{base}1/1000/{d:%Y%m%d}/{h:02}")["Spop250mLocalResdDong"]["row"]
        assert len(row) > 400, f"{d} {h}시 {len(row)}행"
        return d.weekday(), h, row
    with ThreadPoolExecutor(8) as ex:
        for w, h, row in ex.map(one, jobs):
            slot[w, h] += row
    cells = {k: gu_stats(v, weeks) for k, v in slot.items()}
    names = ["서울 전체"] + list(GU.values())
    save("weekday.json", {"from": f"{last - timedelta(days=7 * weeks - 1)}", "to": f"{last}", "weeks": weeks,
                          "gu": {n: [[cells[w, h][n] for h in range(24)] for w in range(7)] for n in names}}, None)
    print(f"weekday.json 저장: {last - timedelta(days=7 * weeks - 1)} ~ {last}")


# ---------- 크리스마스 예보 ----------
def read_zip(path):
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if not name.lower().endswith((".csv", ".txt")):
                continue
            raw = z.open(name)
            head = raw.read(4096); raw.close()
            try:
                head.decode("utf-8-sig"); enc = "utf-8-sig"
            except UnicodeDecodeError as e:
                enc = "utf-8-sig" if e.start > len(head) - 4 else "cp949"
            yield from csv.DictReader(io.TextIOWrapper(z.open(name), encoding=enc, newline=""))


def forecast(path):
    need = ["YMD", "TT", "H_DNG_CD", "SPOP"] + [s + a for s in "MF" for a in AGES]
    pop, seoul = {}, defaultdict(lambda: [0.0, 0.0])
    codes = {p["dong_code"] for p in places() if p["dong_code"]}
    for r in read_zip(path):
        if not all(c in r for c in need):
            sys.exit(f"컬럼이 예상과 다릅니다. 파일 컬럼: {list(r)}")
        num = lambda c: float(r[c]) if r[c] not in ("", "*", None) else 0.0
        d, h, code = r["YMD"].strip(), int(r["TT"]), r["H_DNG_CD"].strip()[:8]
        m, f, t = sum(num("M" + a) for a in AGES), sum(num("F" + a) for a in AGES), num("SPOP")
        a = [num(x + y) + num(x + z) for y, z in (("20", "25"), ("30", "35")) for x in "MF"]  # 남20 여20 남30 여30
        seoul[d, h][0] += m + f; seoul[d, h][1] += t
        if code in codes:
            pop[code, d, h] = (m, f, t, a)
    days = sorted({d for _, d, _ in pop})
    eve = next((d for d in days if d.endswith("1224")), None) or sys.exit("12월 24일이 없는 파일입니다")
    wd = lambda d: date(int(d[:4]), int(d[4:6]), int(d[6:])).weekday()
    skip = {eve[:4] + x for x in ("1224", "1225", "1231")}
    rows = []
    for p in places():
        for d, label in ((eve, "24"), (eve[:4] + "1225", "25")):
            base_days = [x for x in days if x not in skip and wd(x) == wd(d)]
            for h in range(24):
                now = pop.get((p["dong_code"], d, h))
                base = [sum(pop[p["dong_code"], x, h][:2]) for x in base_days if (p["dong_code"], x, h) in pop]
                if not now or not now[2] or not base or not statistics.median(base):
                    continue
                m, f, t, (m20, f20, m30, f30) = now
                ratio = (m + f) / statistics.median(base)
                lq = (m + f) / t / (seoul[d, h][0] / seoul[d, h][1])
                rows.append({"place_name": p["place_name"], "gu": p["gu"], "category": p["category"],
                             "lat": p["lat"], "lng": p["lng"], "date": label, "hour": h,
                             "people": round(t), "young": round(m + f), "female": round(100 * f / (m + f), 1),
                             "female_20s": round(100 * f20 / (m20 + f20), 1) if m20 + f20 else None,
                             "female_30s": round(100 * f30 / (m30 + f30), 1) if m30 + f30 else None,
                             "ratio": round(ratio, 2), "lq": round(lq, 2), "raw": ratio * lq})
    lo, hi = min(r["raw"] for r in rows), max(r["raw"] for r in rows)
    for r in rows:
        r["couple_index"] = round(100 * (r.pop("raw") - lo) / (hi - lo)) if hi > lo else 0
    slot = defaultdict(list)
    for r in rows:
        slot[r["date"], r["hour"]].append(r)
    for rs in slot.values():
        for r in rs:
            r["alternatives"] = alternatives(r, rs, "couple_index")
    save("forecast.json", {"source": eve[:4], "rows": rows})
    print(f"{len(rows)}행 저장, 기준 연도 {eve[:4]}")


def test():
    p = places()
    assert len(p) == 121 and all(len(x["dong_code"]) in (0, 8) for x in p)
    sample = {"AREA_CONGEST_LVL": "여유", "AREA_PPLTN_MIN": "20000", "AREA_PPLTN_MAX": "22000",  # 12/19 11:15 광화문 실제 응답
              "MALE_PPLTN_RATE": "47.3", "FEMALE_PPLTN_RATE": "52.7", "PPLTN_RATE_0": "1.6", "PPLTN_RATE_10": "5.7", "PPLTN_RATE_20": "15.1", "PPLTN_RATE_30": "17.7",
              "PPLTN_RATE_40": "19.7", "PPLTN_RATE_50": "18.6", "PPLTN_RATE_60": "13.2", "PPLTN_RATE_70": "8.4",
              "AREA_CONGEST_MSG": "한산", "REPLACE_YN": "N",
              "RESNT_PPLTN_RATE": "21.8", "PPLTN_TIME": "2026-12-19 11:15",
              "FCST_PPLTN": [{"FCST_TIME": "2026-12-19 12:00", "FCST_CONGEST_LVL": "여유", "FCST_PPLTN_MIN": "22000", "FCST_PPLTN_MAX": "24000"}]}
    r = parse_live(p[0], sample)
    assert abs(sum(r["ages"].values()) - 100) < 0.5 and r["ages"]["20s"] == 15.1 and r["young"] == 32.8 and r["crowd_raw"] == 1.003 and r["next"][0]["level"] == 1
    shop = lambda lv: {"CMRCL_RSB": [{"RSB_MID_CTGR": "한식", "RSB_PAYMENT_LVL": lv}, {"RSB_MID_CTGR": "병원", "RSB_PAYMENT_LVL": "분주한"}]}
    assert solo_meal(shop("한산한"), 1)["solo_meal"] == 100 and solo_meal(shop("분주한"), 4)["solo_meal"] == 0 and solo_meal(None, 1)["solo_meal"] is None
    dong = {"H_DNG_CD": "11260520     ", "SPOP": "180", "M00": "*", "M20": "30", "M25": "30", "F35": "60", "F70": "60"}
    u = gu_stats([dong, dong], 2)["중랑구"]  # 공백이 붙은 코드, 가려진 값 *, 2일 평균
    assert u["people"] == 180 and u["male"] == 33.3 and u["female"] == 66.7 and u["ages"]["20s"] == 33.3 and u["ages"]["70+"] == 33.3
    import tempfile
    global save
    got, real = {}, save
    save = lambda n, d: got.update(d)
    hong = next(x for x in p if x["place_name"] == "홍대 관광특구")["dong_code"]
    cols = ["YMD", "TT", "H_DNG_CD", "SPOP"] + [s + a for s in "MF" for a in AGES]
    with tempfile.TemporaryDirectory() as t:
        z = Path(t) / "x.zip"
        out = io.StringIO(); w = csv.writer(out); w.writerow(cols)
        for day in range(1, 32):
            for code in {x["dong_code"] for x in p if x["dong_code"]}:
                v = 20 if code == hong and day in (24, 25) else 10  # 홍대만 크리스마스에 2배
                w.writerow([f"202512{day:02}", "19", code + "     ", 200] + [v] * 8)
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("a.csv", out.getvalue())
        forecast(z)
    save = real
    h = next(r for r in got["rows"] if r["place_name"] == "홍대 관광특구" and r["date"] == "24")
    assert h["ratio"] == 2.0 and h["couple_index"] == 100 and h["female"] == h["female_20s"] == h["female_30s"] == 50.0 and len(h["alternatives"]) == 3
    print("검사 통과")


if __name__ == "__main__":
    a = sys.argv[1:] or [""]
    if a[0] == "live": live()
    elif a[0] == "forecast" and len(a) == 2: forecast(a[1])
    elif a[0] == "weekday": weekday()
    elif a[0] == "test": test()
    else: sys.exit(__doc__)
