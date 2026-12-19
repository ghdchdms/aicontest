"""
결합·점수 로직 검증용 테스트.
주의: 여기 데이터는 공공데이터 원본의 '열 구조'만 흉내 낸 테스트 전용 가짜 값입니다(분석·발표용 아님).
실행: python -m pytest -q   (또는 python tests/test_core.py)
"""
import io
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spotwise_core import (INDUSTRIES, aggregate_stores, cluster, combine, demo_frame, load_standard,  # noqa: E402
                           map_industry, norm_dong, read_csv_auto, score, scenario_score)


def stores_raw():
    rows = []
    def add(gu, dong, large, mid, small, n):
        rows.extend([dict(상호명="x", 상권업종대분류명=large, 상권업종중분류명=mid, 상권업종소분류명=small,
                          시도명="부산광역시", 시군구명=gu, 행정동명=dong)] * n)
    add("부산진구", "부전1동", "음식", "커피점/카페", "카페", 5)
    add("부산진구", "부전1동", "음식", "분식", "떡볶이", 3)
    add("부산진구", "부전1동", "음식", "제과제빵떡케익", "제과점", 2)
    add("부산진구", "부전1동", "음식", "한식", "한식/백반", 4)
    add("부산진구", "부전1동", "음식", "유흥주점", "호프", 6)       # 음식점에서 제외
    add("중구", "중앙동", "음식", "커피점/카페", "카페", 4)
    add("영도구", "중앙동", "음식", "커피점/카페", "카페", 2)       # 동명이인 중앙동
    add("해운대구", "우1동", "음식", "커피점/카페", "카페", 7)
    add("해운대구", "우1동", "소매", "종합소매", "편의점", 3)
    rows.append(dict(상호명="서울가게", 상권업종대분류명="음식", 상권업종중분류명="커피점/카페",
                     상권업종소분류명="카페", 시도명="서울특별시", 시군구명="강남구", 행정동명="역삼1동"))
    return pd.DataFrame(rows)


def resident_raw():   # MOIS 형식: 통반 단위 + 2개월
    rows = []
    for m, k in (("202508", 1), ("202509", 2)):
        for tong, pop in ((1, 1000), (2, 1500)):
            rows.append(dict(statsYm=m, ctpvNm="부산광역시", sggNm="부산진구", dongNm="부전제1동", tong=tong, totNmprCnt=pop * k))
        rows.append(dict(statsYm=m, ctpvNm="부산광역시", sggNm="중구", dongNm="중앙동", tong=1, totNmprCnt=3000 * k))
        rows.append(dict(statsYm=m, ctpvNm="부산광역시", sggNm="영도구", dongNm="중앙동", tong=1, totNmprCnt=2000 * k))
        rows.append(dict(statsYm=m, ctpvNm="부산광역시", sggNm="해운대구", dongNm="우1동", tong=1, totNmprCnt=9000 * k))
    return pd.DataFrame(rows)


def living_raw():     # 구 정보 없음 + 성별 분할 행
    rows = []
    for dong, (w, v) in {"부전1동": (4000, 6000), "우1동": (3000, 5000), "중앙동": (100, 100)}.items():
        for g in ("남", "여"):
            rows.append(dict(기준년월="202509", 행정동코드="x", 행정동명=dong, 성별=g, 주거인구=500,
                             직장인구=w / 2, 방문인구=v / 2))
    return pd.DataFrame(rows)


def test_industry_mapping_order():
    assert map_industry("음식", "분식", "떡볶이") == "분식"          # 원본 버그: 디저트로 분류됨
    assert map_industry("음식", "제과제빵떡케익", "제과점") == "디저트"
    assert map_industry("음식", "유흥주점", "호프") == "기타"
    assert map_industry("소매", "종합소매", "편의점") == "소매점"


def test_norm_dong():
    assert norm_dong("부전제1동") == norm_dong("부전 1동") == "부전1동"


def test_aggregate_stores_filters_busan():
    out, info = aggregate_stores(stores_raw())
    assert info["raw_rows"] == len(stores_raw()) and info["busan_rows"] == info["raw_rows"] - 1
    q = out.set_index(["gu", "dong", "industry"])["store_count"]
    assert q[("부산진구", "부전1동", "카페")] == 5 and q[("부산진구", "부전1동", "분식")] == 3
    assert ("부산진구", "부전1동", "음식점") in q.index and q[("부산진구", "부전1동", "음식점")] == 4


def test_zero_store_dongs_are_kept():
    out, _ = aggregate_stores(stores_raw())
    q = out.set_index(["gu", "dong", "industry"])["store_count"]
    assert q[("해운대구", "우1동", "분식")] == 0          # 분식 점포가 없는 동도 후보에 포함
    assert len(out) == out[["gu", "dong"]].drop_duplicates().shape[0] * 5


def test_combine_end_to_end():
    df, rep = combine(stores_raw(), living_raw(), resident_raw())
    assert rep["resident"]["month"] == "202509"                       # 최신월 선택
    row = df[(df.dong == "부전1동") & (df.industry == "카페")].iloc[0]
    assert row.resident_population == (1000 + 1500) * 2               # 통반 합산, 월 중복 합산 없음
    assert row.floating_population == 10000                           # 직장+방문 (성별 행 합산)
    # 동명이인 '중앙동'은 생활인구에 구 정보가 없어 제외 / 주민등록은 구 기준 결합
    assert "중앙동" not in df.dong.tolist()
    assert "중앙동" in rep["merge"]["ambiguous_excluded"]
    assert rep["merge"]["matched_dongs"] == 2 and rep["merge"]["store_dongs"] == 4
    assert df.rent_index.isna().all()                                 # 임대료는 만들어내지 않음


def test_store_zip_and_chunks(tmp_path=None):
    import zipfile, tempfile, os
    d = pd.concat([stores_raw()] * 3, ignore_index=True)     # 서울 행 포함
    raw = d.to_csv(index=False).encode("cp949")
    d1 = tempfile.mkdtemp(); zp = os.path.join(d1, "all.zip")
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("상가_전국.csv", raw)
    from spotwise_core import read_store_csv
    a = read_store_csv(raw); b = read_store_csv(zp)
    assert len(a) == len(b) == len(d) - 3 and (a["시도명"] == "부산광역시").all()
    out, _ = aggregate_stores(b)
    assert out.store_count.sum() == aggregate_stores(stores_raw())[0].store_count.sum() * 3


def test_real_world_headers_and_total_rows():
    # 행안부 주민등록(통반) 형식: 열 이름에 괄호, 통계년월, 계
    res = pd.DataFrame([{"행정기관코드": "1", "시도명": "부산광역시", "시군구명": "부산진구", "읍면동(행정동)명": "부전1동",
                         "통": 1, "반": 1, "통계년월": "202512", "계": "1,000", "남자": 500, "여자": 500}])
    # 연령 생활인구: 연령별 행 + '합계' 행이 섞여 있어도 이중 합산하지 않기
    liv = pd.DataFrame([dict(기준년월="202512", 행정동명="부전1동", 연령대="20대", 주거인구=1, 직장인구=100, 방문인구=200),
                        dict(기준년월="202512", 행정동명="부전1동", 연령대="30대", 주거인구=1, 직장인구=300, 방문인구=400),
                        dict(기준년월="202512", 행정동명="부전1동", 연령대="합계", 주거인구=2, 직장인구=400, 방문인구=600)])
    df, rep = combine(stores_raw(), liv, res)
    r = df[(df.dong == "부전1동") & (df.industry == "카페")].iloc[0]
    assert r.resident_population == 1000 and r.floating_population == 1000


def test_read_cp949_roundtrip():
    b = stores_raw().head(3).to_csv(index=False).encode("cp949")
    assert read_csv_auto(b).iloc[0]["시도명"] == "부산광역시"


def test_scoring_and_scenario_consistency():
    d, ctx = score(demo_frame(), "카페")
    assert not ctx["use_rent"] is False                               # 데모엔 임대료 있음
    assert d.fit_score.between(0, 100).all()
    top = d.iloc[0]
    assert scenario_score(top, ctx) == top.fit_score                  # 0% 변화 = 기준 점수(원본 버그 수정)
    assert scenario_score(top, ctx, comp_delta=50) < top.fit_score    # 경쟁 증가 → 하락
    assert scenario_score(top, ctx, pop_delta=50) >= top.fit_score    # 생활인구 증가 → 상승/동일


def test_rent_missing_reweights():
    df = demo_frame().assign(rent_index=np.nan)
    d, ctx = score(df, "카페")
    assert ctx["use_rent"] is False and abs(sum(ctx["w"]) - 1) < 1e-9 and ctx["w"][2] == 0
    assert d.fit_score.max() == 100.0 or d.fit_score.max() > 60       # 임대료 10점 고정 가산 없음


def test_cluster_labels():
    d, ctx = score(demo_frame(), "카페")
    c = cluster(d, ctx)
    assert c.cluster.nunique() <= 3 and c.cluster.str.contains("수요").all()


def test_standard_loader():
    csv = "dong,industry,store_count,resident_population,floating_population\n가동,카페,10,1000,2000\n"
    out = load_standard(pd.read_csv(io.StringIO(csv), dtype=str))
    assert out.loc[0, "gu"] == "" and np.isnan(out.loc[0, "rent_index"])


if __name__ == "__main__":
    import traceback
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print("PASS", name)
            except Exception:
                fails += 1; print("FAIL", name); traceback.print_exc()
    sys.exit(1 if fails else 0)
