"""PRD 7장 계산식. 입력이 같으면 항상 같은 값이 나온다."""

CROWD = {1: 0, 2: 33, 3: 67, 4: 100}
TOLERANCE = {"any": 0.2, "some": 0.6, "none": 0.8}  # 상관없어요 / 적당히만 / 한 쌍도 보기 싫어요
DATE_FOOD = ("일식/중식/양식", "제과/커피/패스트푸드", "스포츠/문화/레저")
EASY_FOOD = ("한식", "기타요식", "제과/커피/패스트푸드", "편의점")


def spread(vals):
    """최소~최대를 0~1로 바꾸는 함수"""
    v = [x for x in vals if x is not None]
    if not v:
        return lambda x: None  # 상권 API가 멈추면 그 항목만 뺀다
    lo, hi = min(v), max(v)
    return lambda x: None if x is None else min(1, max(0, (x - lo) / ((hi - lo) or 1)))


def couple_base(rows, spots):
    """7.1 커플 비중 지수. rows: young, visitor, female, date_pay(없으면 None). 값이 없는 항목은 빼고 나머지로 계산.
    spots: {장소: 1 | 0.5} 데이트 명소 표. 비어 있으면 명소 항목 전체를 뺀다."""
    n = {k: spread([r[k] for r in rows]) for k in ("young", "visitor", "date_pay")}
    even = spread([-abs(r["female"] - 50) for r in rows])
    out = []
    for r in rows:
        part = [(30, n["young"](r["young"])), (20, n["date_pay"](r["date_pay"])), (15, n["visitor"](r["visitor"])), (10, even(-abs(r["female"] - 50)))]
        if spots:
            part.append((25, spots.get(r["place_name"], 0)))
        part = [(w, v) for w, v in part if v is not None]
        out.append(100 * sum(w * v for w, v in part) / sum(w for w, _ in part))
    return out


def density(base, level):
    """7.2 커플 밀도"""
    return round(min(100, base * (0.4 + 0.2 * level)))


def comfort(dens, level, w=0.6):
    """7.3 솔로 쾌적 점수"""
    return round(100 - (w * dens + (1 - w) * CROWD[level]))


def meet(female, share, sex):
    """7.4 인연 점수. 성별을 밝히지 않으면 성비가 고를수록 높다."""
    other = {"M": female, "F": 100 - female}.get(sex, 50 - abs(female - 50))
    return round(other * share / 100, 1)


def solo_meal(pay):
    """7.5 혼밥 용이도. pay: {업종: [결제 건수, 결제액]}"""
    total = sum(c for c, _ in pay.values())
    if not total:
        return None
    share = 100 * sum(pay[k][0] for k in EASY_FOOD if k in pay) / total
    grade = 2 if share >= 70 else 1 if share >= 50 else 0
    amount = sum(a for _, a in pay.values()) or 1
    pair = 100 * pay.get("일식/중식/양식", [0, 0])[1] / amount
    if pair > 40:
        grade = max(0, grade - 1)
    return {"share": round(share), "grade": ("어려움", "보통", "쉬움")[grade], "count": total}


def date_pay(pay):
    amount = sum(a for _, a in pay.values())
    return 100 * sum(pay[k][1] for k in DATE_FOOD if k in pay) / amount if amount else None


def verdict(now, before, after):
    """5.2.4 한 줄 판정 -> (단계, 문구, 권하는 쪽)"""
    if now >= 65:
        return 1, "가도 좋아요", None
    side = [(s, k) for s, k in ((after, "after"), (before, "before")) if s is not None and s >= 65]
    if side:
        return 2, "시간만 바꾸세요", max(side)[1]
    return (3, "각오하고 가세요", None) if now >= 25 else (4, "오늘은 피하세요", None)


def test():
    assert density(69, 3) == 69 and density(60, 1) == 36 and density(99, 4) == 100
    assert comfort(69, 3) == 32 and comfort(0, 1) == 100  # 69점, 약간 붐빔 -> 32점은 PRD 5.2.7 경우 A와 같다
    assert verdict(32, 10, 75) == (2, "시간만 바꾸세요", "after") and verdict(29, 20, 40)[0] == 3 and verdict(9, 20, 40)[0] == 4 and verdict(80, None, None)[0] == 1
    assert meet(57.1, 54.7, "M") == 31.2 and solo_meal({"한식": [65, 50], "일식/중식/양식": [35, 50]})["grade"] == "어려움"  # PRD 5.4.4, 5.2.7 경우 C
    rows = [{"place_name": "a", "young": 50, "visitor": 80, "female": 50, "date_pay": None}, {"place_name": "b", "young": 20, "visitor": 30, "female": 60, "date_pay": 10}]
    assert couple_base(rows, {}) == [100, 0] and couple_base(rows, {"b": 1})[0] < 100
    assert 0 <= couple_base([{**r, "date_pay": None} for r in rows], {"b": 1})[1] <= 100  # 결제 값이 하나도 없을 때
    print("계산식 검사 통과")


if __name__ == "__main__":
    test()
