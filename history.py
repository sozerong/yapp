"""지난 크리스마스 생활인구로 올해 날짜별 추정표 dates.json 을 만든다. 새 파일을 받았을 때 한 번만 실행.

python history.py 250_LOCAL_RESD_ADMDONG_202312.zip ..._202412.zip ..._202512.zip

- 12/25: 공휴일이므로 그해 12월 일요일과 비교한 배율을 구해 올해 일요일 평소 값에 곱한다
- 12/24, 12/31: 평일이었던 해만 골라 같은 요일과 비교한 배율을 올해 목요일 평소 값에 곱한다
- 그 밖의 날: 최근 4주 같은 요일 평균
"""
import csv, io, json, statistics, sys, zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import solo_data as sd

NEAR = {"서울대공원": "11650652", "아차산": "11215770"}  # 중심점이 서울 경계 밖이라 가장 가까운 동을 쓴다
HEAD = {"0~9": 0, "10~14": 1, "15~19": 1, "20~24": 2, "25~29": 2, "30~34": 3, "35~39": 3, "40~44": 4, "45~49": 4,
        "50~54": 5, "55~59": 5, "60~64": 6, "65~69": 6, "70": 7}


def code_of(p):
    return p["dong_code"] or NEAR[p["place_name"]]


def vec(total, pairs):
    """[전체, 남 0~7, 여 0~7] 로 통일. pairs = (성별 0/1, 나이 구간 0~7, 값)"""
    v = [float(total)] + [0.0] * 16
    for s, a, x in pairs:
        if x not in ("*", "", None):
            v[1 + 8 * s + a] += float(x)
    return v


def read(path, codes):
    """파일 하나 -> {(코드, 날짜, 시): vec}"""
    out = {}
    with zipfile.ZipFile(path) as z:
        rd = csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]), encoding="cp949", newline=""))
        head = next(rd)
        if head[:4] != ["일자", "시간", "행정동코드", "생활인구합계"]:
            sys.exit(f"컬럼이 예상과 다릅니다: {head[:5]}")
        col = [(i, 0 if h[0] == "남" else 1, HEAD[h.split()[1].replace("세", "")]) for i, h in enumerate(head) if i > 3]
        for r in rd:
            c = r[2].strip()[:8]
            if c in codes:
                out[c, r[0], int(r[1])] = vec(r[3], ((s, a, r[i]) for i, s, a in col))
    return out


def mean(vs):
    return [sum(x) / len(vs) for x in zip(*vs)]


def cell(v):
    """[인구, 여성%, 나이대% 8개, 20대 중 여성%, 30대 중 여성%]"""
    m, f = v[1:9], v[9:17]
    t = sum(m) + sum(f) or 1
    return [round(v[0]), round(100 * sum(f) / t, 1)] + [round(100 * (a + b) / t, 1) for a, b in zip(m, f)] + \
           [round(100 * f[i] / (m[i] + f[i] or 1), 1) for i in (2, 3)]


def recent(codes):
    """최근 4주 요일별 평균 {(코드, 요일, 시): vec}"""
    base = f"http://openapi.seoul.go.kr:8088/{sd.api_key()}/json/Spop250mLocalResdDong/1/1000/"
    last = date.fromisoformat(json.loads((sd.HERE / "weekday.json").read_text(encoding="utf-8"))["to"])
    acc = defaultdict(list)

    def one(j):
        d, h = j
        return d.weekday(), h, sd.get_url(f"{base}{d:%Y%m%d}/{h:02}")["Spop250mLocalResdDong"]["row"]
    with ThreadPoolExecutor(8) as ex:
        for w, h, rows in ex.map(one, [(last - timedelta(days=i), h) for i in range(28) for h in range(24)]):
            for r in rows:
                c = r["H_DNG_CD"].strip()[:8]
                if c in codes:
                    acc[c, w, h].append(vec(r["SPOP"], ((s, int(k[1:]) // 10, v) for k, v in r.items()
                                                        for s in ("MF".find(k[0]),) if s >= 0 and k[1:].isdigit())))
    return {k: mean(v) for k, v in acc.items()}


def ratios(D, codes, md, holiday):
    """{(코드, 시): {연도: (배율, 그날 vec)}}"""
    out = defaultdict(dict)
    years = sorted({d[:4] for _, d, _ in D})
    for y in years:
        day = date(int(y), int(md[:2]), int(md[2:]))
        if not holiday and day.weekday() >= 5:
            continue
        wd = 6 if holiday else day.weekday()
        base = [f"{y}12{i:02}" for i in range(1, 32) if i not in (24, 25, 31) and date(int(y), 12, i).weekday() == wd]
        for c in codes:
            for h in range(24):
                b = statistics.median(D[c, d, h][0] for d in base)
                out[c, h][y] = (D[c, y + md, h][0] / b, D[c, y + md, h], b)
    return out


def main(paths):
    P = sd.places()
    codes = {code_of(p) for p in P}
    D = {}
    for p in paths:
        D.update(read(p, codes))
    print("읽음", len(D), "동", len(codes))
    now = recent(codes)
    dong, check = {c: {str(w): [cell(now[c, w, h]) for h in range(24)] for w in range(7)} for c in codes}, {}
    for md, holiday, wd in (("1224", False, 3), ("1225", True, 6), ("1231", False, 3)):
        R = ratios(D, codes, md, holiday)
        err, naive = [], []
        for (c, h), y in R.items():
            if len(y) > 1 and h >= 8:  # 한 해를 빼고 나머지로 맞혀 본다
                for k, (_, v, b) in y.items():
                    guess = b * statistics.mean(r for j, (r, _, _) in y.items() if j != k)
                    err.append(abs(guess - v[0]) / v[0]); naive.append(abs(b - v[0]) / v[0])
        check[md] = {"years": sorted({k for y in R.values() for k in y}), "error": round(100 * statistics.mean(err), 1), "error_without_ratio": round(100 * statistics.mean(naive), 1)}
        for c in codes:
            cells = []
            for h in range(24):
                r = statistics.mean(x[0] for x in R[c, h].values())
                v = mean([x[1] for x in R[c, h].values()])
                cells.append(cell([now[c, wd, h][0] * r] + v[1:]) + [round(r, 2)])
            dong[c][md] = cells
    sd.save("dates.json", {"made": datetime.now(sd.KST).isoformat(timespec="seconds"), "check": check, "dong": dong}, None)
    print(json.dumps(check, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:] or sys.exit(__doc__))
