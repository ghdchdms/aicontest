"""
SpotWise AI 핵심 로직
  1) 공공데이터 3종(상가정보 · 생활인구 · 주민등록 인구)을 행정동 기준으로 결합
  2) 입점 적합도 점수화
  3) K-Means 상권 유형 군집화
  4) 가정값 기반 시나리오 점수

app.py(Streamlit)와 build_dataset.py(명령줄)가 같은 코드를 공유합니다.
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

INDUSTRIES = ["카페", "디저트", "분식", "음식점", "소매점"]
STD_COLS = ["gu", "dong", "industry", "store_count",
            "resident_population", "floating_population", "rent_index"]

# ──────────────────────────────────────────────────────────────
# 공통 유틸
# ──────────────────────────────────────────────────────────────
def _is_xlsx(raw: bytes) -> bool:
    import zipfile
    try:
        return "xl/workbook.xml" in zipfile.ZipFile(io.BytesIO(raw)).namelist()
    except Exception:
        return False


def read_csv_auto(src, usecols=None) -> pd.DataFrame:
    """경로·바이트·업로드 객체를 받아 UTF-8 / CP949 / EUC-KR 순서로 읽는다. 모든 열은 문자열."""
    if isinstance(src, (bytes, bytearray)):
        raw = bytes(src)
    elif hasattr(src, "getvalue"):
        raw = src.getvalue()
    elif hasattr(src, "read"):
        raw = src.read()
    else:
        with open(src, "rb") as f:
            raw = f.read()
    if raw[:2] == b"PK" and _is_xlsx(raw):
        return pd.read_excel(io.BytesIO(raw), dtype=str)
    last_err = None
    for enc in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError as e:
            last_err = e
            continue
        return pd.read_csv(io.StringIO(text), dtype=str, low_memory=False, usecols=usecols)
    raise ValueError(f"CSV 인코딩을 인식하지 못했습니다(UTF-8/CP949/EUC-KR 시도): {last_err}")


def _clean_header(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [re.sub(r"\s+", "", str(c)).replace("\ufeff", "") for c in df.columns]
    return df


def _find(df: pd.DataFrame, names) -> Optional[str]:
    low = {c.lower(): c for c in df.columns}
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    return None


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(",", "", regex=False).str.strip(), errors="coerce")


def norm_dong(x) -> str:
    """행정동 이름 비교용 정규화: 공백·가운데점 제거, '부전제1동' → '부전1동'."""
    s = re.sub(r"\s+", "", str(x))
    s = s.replace("·", "").replace("ㆍ", "").replace(".", "")
    return re.sub(r"제(\d)", r"\1", s)


def norm_gu(x) -> str:
    s = re.sub(r"\s+", "", str(x))
    return s.replace("부산광역시", "")


def _month_key(s: pd.Series) -> pd.Series:
    """'2025-09', '202509', '20250915' → '202509'"""
    return s.astype(str).str.replace(r"\D", "", regex=True).str[:6]


def _pick_month(df: pd.DataFrame, mcol: Optional[str], month: Optional[str]):
    if mcol is None:
        return df, None
    df = df.copy()
    df["_m"] = _month_key(df[mcol])
    df = df[df["_m"].str.len() == 6]
    if df.empty:
        return df, None
    chosen = month or df["_m"].max()
    return df[df["_m"] == chosen].copy(), chosen


def _split_admin(df: pd.DataFrame, dcol: str, gcol: Optional[str], scol: Optional[str]):
    """'부산광역시 중구 중앙동' 처럼 한 칸에 합쳐진 행정기관명을 시도/구/동으로 분리."""
    if gcol is not None:
        return df[gcol], df[dcol]
    parts = df[dcol].astype(str).str.strip().str.split(r"\s+", expand=True)
    if parts.shape[1] >= 3 and (parts[2].notna().mean() > 0.5):
        if scol is None:
            df["_sido"] = parts[0]
        return parts[1], parts[2]
    if parts.shape[1] >= 2:                       # '중구 중앙동' 형태
        ok = parts[1].notna() & parts[0].astype(str).str.endswith(("구", "군"))
        nonblank = parts[0].astype(str).str.len() > 0
        if nonblank.any() and ok.sum() / nonblank.sum() > 0.9:
            return parts[0].where(ok, ""), parts[1].fillna("")
    return pd.Series([""] * len(df), index=df.index), df[dcol]


def _busan_only(df: pd.DataFrame, scol: Optional[str]) -> pd.DataFrame:
    if scol is not None:
        return df[df[scol].astype(str).str.contains("부산", na=False)]
    if "_sido" in df.columns:
        return df[df["_sido"].astype(str).str.contains("부산", na=False)]
    return df


# ──────────────────────────────────────────────────────────────
# 1) 상가(상권)정보 → 행정동 × 업종 점포 수
# ──────────────────────────────────────────────────────────────
_STORE_WANT = {"시도명", "시군구명", "행정동명", "상권업종대분류명", "상권업종중분류명", "상권업종소분류명"}

def map_industry(large: str, mid: str, small: str) -> str:
    """분식을 디저트보다 먼저 검사(‘떡볶이’가 ‘떡’에 걸리지 않도록). 주점류는 음식점에서 제외."""
    text = f"{mid} {small}"
    if any(k in text for k in ("카페", "커피", "비알코올")):
        return "카페"
    if any(k in text for k in ("분식", "김밥", "떡볶이", "라면")):
        return "분식"
    if any(k in text for k in ("제과", "제빵", "베이커리", "케이크", "케익", "아이스크림",
                               "빙수", "디저트", "도넛", "와플", "마카롱")):
        return "디저트"
    if any(k in text for k in ("주점", "유흥", "호프", "술집")):
        return "기타"
    if "음식" in large:
        return "음식점"
    if "소매" in large:
        return "소매점"
    return "기타"


def _store_chunks(fh, chunksize=200_000):
    """상가 CSV를 조각(chunk)으로 읽으며 부산만 남긴다 → 전국 파일이어도 메모리를 적게 쓴다."""
    sample = fh.read(2_000_000)
    fh.seek(0)
    enc = "utf-8-sig"
    try:
        sample.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        enc = "utf-8-sig" if e.start >= len(sample) - 4 else "cp949"
    want = lambda c: re.sub(r"\s+", "", c).lstrip("\ufeff") in _STORE_WANT
    parts = []
    for ch in pd.read_csv(fh, encoding=enc, dtype=str, usecols=want, chunksize=chunksize, low_memory=False):
        sc = next((c for c in ch.columns if re.sub(r"\s+", "", c) == "시도명"), None)
        parts.append(ch[ch[sc].astype(str).str.contains("부산", na=False)] if sc else ch)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def read_store_csv(src) -> pd.DataFrame:
    """상가정보 CSV 또는 ZIP(압축 해제 불필요)을 읽는다. 경로·바이트·업로드 객체 모두 가능."""
    import zipfile
    if isinstance(src, (bytes, bytearray)):
        fh = io.BytesIO(bytes(src))
    elif hasattr(src, "getvalue"):
        fh = io.BytesIO(src.getvalue())
    elif hasattr(src, "read"):
        fh = io.BytesIO(src.read())
    else:
        fh = open(src, "rb")
    try:
        if fh.read(2) == b"PK":
            fh.seek(0)
            zf = zipfile.ZipFile(fh)
            def fix(n):  # 한글 파일명 깨짐 보정
                try:
                    return n.encode("cp437").decode("cp949")
                except Exception:
                    return n
            csvs = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not csvs:
                raise ValueError("ZIP 안에서 CSV 파일을 찾지 못했습니다.")
            pick = [n for n in csvs if "부산" in n or "부산" in fix(n) or "busan" in n.lower()] or csvs
            return pd.concat([_store_chunks(zf.open(n)) for n in pick], ignore_index=True)
        fh.seek(0)
        return _store_chunks(fh)
    finally:
        fh.close()


def aggregate_stores(raw: pd.DataFrame):
    df = _clean_header(raw)
    dcol = _find(df, ["행정동명", "행정동"])
    if dcol is None:
        raise ValueError("상가 파일에서 '행정동명' 열을 찾지 못했습니다. 소상공인시장진흥공단 상가(상권)정보 CSV가 맞는지 확인하세요.")
    gcol = _find(df, ["시군구명", "시군구"])
    scol = _find(df, ["시도명", "시도"])
    lcol = _find(df, ["상권업종대분류명"])
    mcol = _find(df, ["상권업종중분류명"])
    ncol = _find(df, ["상권업종소분류명"])
    if not any([lcol, mcol, ncol]):
        raise ValueError("상가 파일에서 업종 분류 열(상권업종대/중/소분류명)을 찾지 못했습니다.")
    n_raw = len(df)
    if scol:
        df = df[df[scol].astype(str).str.contains("부산", na=False)]
    n_busan = len(df)
    df = df.assign(_gu=df[gcol].fillna("") if gcol else "", _dong=df[dcol].fillna("").astype(str).str.strip())
    df = df[df["_dong"] != ""]
    for c, name in ((lcol, "_l"), (mcol, "_m"), (ncol, "_n")):
        df[name] = df[c].fillna("") if c else ""
    combos = df[["_l", "_m", "_n"]].drop_duplicates()
    combos["industry"] = [map_industry(a, b, c) for a, b, c in zip(combos["_l"], combos["_m"], combos["_n"])]
    df = df.merge(combos, on=["_l", "_m", "_n"], how="left")
    ind_counts = df["industry"].value_counts().to_dict()
    all_dongs = df[["_gu", "_dong"]].drop_duplicates().rename(columns={"_gu": "gu", "_dong": "dong"})
    df = df[df["industry"].isin(INDUSTRIES)]
    cnt = (df.groupby(["_gu", "_dong", "industry"], as_index=False).size()
             .rename(columns={"size": "store_count", "_gu": "gu", "_dong": "dong"}))
    # 해당 업종 점포가 0개인 동도 후보에 포함(경쟁 0은 가장 유리한 경우일 수 있음)
    grid = all_dongs.merge(pd.DataFrame({"industry": INDUSTRIES}), how="cross")
    out = grid.merge(cnt, on=["gu", "dong", "industry"], how="left")
    out["store_count"] = out["store_count"].fillna(0).astype(int)
    out["gu_key"] = out["gu"].map(norm_gu)
    out["dong_key"] = out["dong"].map(norm_dong)
    info = {"raw_rows": int(n_raw), "busan_rows": int(n_busan),
            "dongs": int(out[["gu_key", "dong_key"]].drop_duplicates().shape[0]),
            "industry_rows": {k: int(v) for k, v in ind_counts.items()},
            "has_gu": bool(gcol)}
    return out, info


# ──────────────────────────────────────────────────────────────
# 2) 주민등록 인구 → 행정동 거주인구
# ──────────────────────────────────────────────────────────────
_DONG = ["행정동명", "읍면동(행정동)명", "읍면동명", "dongNm", "동명", "읍면동", "행정동", "adstrdNm", "행정기관명", "행정기관"]
_GU = ["시군구명", "sggNm", "자치구", "자치구명", "구군", "시군구", "구"]
_SIDO = ["시도명", "ctpvNm", "시도"]
_MONTH = ["기준년월", "통계년월", "statsYm", "기준월", "기준연월", "년월", "STDR_YM", "기준일자", "기준일"]


def load_resident(raw: pd.DataFrame, month: Optional[str] = None):
    df = _clean_header(raw)
    dcol, gcol, scol = _find(df, _DONG), _find(df, _GU), _find(df, _SIDO)
    if dcol is None:
        raise ValueError("주민등록 인구 파일에서 행정동 열(행정동명/dongNm 등)을 찾지 못했습니다.")
    tcol = _find(df, ["총인구수", "totNmprCnt", "총인구", "인구수", "거주인구", "주민등록인구", "합계", "총계", "계"])
    if tcol:
        df["_pop"] = _num(df[tcol])
    else:
        m, f = _find(df, ["남자인구수", "maleNmprCnt", "남자"]), _find(df, ["여자인구수", "femlNmprCnt", "여자"])
        if not (m and f):
            raise ValueError("주민등록 인구 파일에서 인구수 열(총인구수/totNmprCnt 등)을 찾지 못했습니다.")
        df["_pop"] = _num(df[m]).fillna(0) + _num(df[f]).fillna(0)
    df = _busan_only(df, scol) if scol else df
    gu, dong = _split_admin(df, dcol, gcol, scol)
    df = _busan_only(df.assign(_gu=gu, _dong=dong), scol)
    df = df.dropna(subset=["_pop"])
    df = df[df["_dong"].astype(str).str.strip() != ""]
    df, used = _pick_month(df, _find(df, _MONTH), month)
    if df.empty:
        raise ValueError("주민등록 인구 파일에서 부산 데이터를 찾지 못했습니다(시도명/기준월 확인).")
    df["gu_key"] = df["_gu"].map(norm_gu)
    df["dong_key"] = df["_dong"].map(norm_dong)
    out = df.groupby(["gu_key", "dong_key"], as_index=False)["_pop"].sum().rename(columns={"_pop": "resident_population"})
    has_gu = bool((out["gu_key"] != "").any())
    return out, {"month": used, "dongs": int(len(out)), "has_gu": has_gu}


# ──────────────────────────────────────────────────────────────
# 3) 생활인구 → 행정동 유동(직장+방문) 인구
# ──────────────────────────────────────────────────────────────
def load_living(raw: pd.DataFrame, month: Optional[str] = None):
    df = _clean_header(raw)
    dcol, gcol, scol = _find(df, _DONG), _find(df, _GU), _find(df, _SIDO)
    if dcol is None:
        raise ValueError("생활인구 파일에서 행정동 열(행정동명 등)을 찾지 못했습니다.")
    res_c = _find(df, ["주거인구", "주거인구수", "평균주거인구수", "resident"])
    wrk_c = _find(df, ["직장인구", "직장인구수", "평균직장인구수", "workplace"])
    vis_c = _find(df, ["방문인구", "방문인구수", "평균방문인구수", "visit"])
    tot_c = _find(df, ["생활인구", "총생활인구수", "생활인구수", "총생활인구", "tot_lvpop_co", "합계", "계"])
    notes = []
    if res_c:
        df["_res"] = _num(df[res_c])
    if wrk_c and vis_c:
        df["_float"] = _num(df[wrk_c]).fillna(0) + _num(df[vis_c]).fillna(0)
        definition = "직장인구 + 방문인구 (주거인구 제외)"
    elif tot_c:
        df["_float"] = _num(df[tot_c])
        definition = "생활인구 총계 (주거인구 포함)"
        notes.append("생활인구 총계에 주거인구가 포함되어 있어 거주인구가 수요 지표에 이중 반영될 수 있습니다. "
                     "주거/직장/방문 열이 있는 파일을 쓰면 더 정확합니다.")
    else:
        raise ValueError("생활인구 파일에서 직장·방문 인구 또는 생활인구 총계 열을 찾지 못했습니다.")
    gu, dong = _split_admin(df, dcol, gcol, scol)
    df = _busan_only(df.assign(_gu=gu, _dong=dong), scol)
    for c in [c for c in df.columns if ("연령" in c or "성별" in c or "나이" in c) and c not in (dcol, gcol)]:
        tot_rows = df[c].astype(str).str.replace(r"\s", "", regex=True).isin(["계", "합계", "전체", "총계", "소계"])
        if tot_rows.any():
            df = df[~tot_rows]
            notes.append(f"'{c}' 열의 합계 행은 이중 합산을 막기 위해 제외했습니다.")
    df = df.dropna(subset=["_float"])
    blank = df["_dong"].astype(str).str.strip().isin(["", "nan"])
    if blank.any():
        notes.append(f"행정동 이름이 비어 있는 행 {int(blank.sum())}개는 결합할 수 없어 제외했습니다.")
        df = df[~blank]
    df, used = _pick_month(df, _find(df, _MONTH), month)
    if df.empty:
        raise ValueError("생활인구 파일에서 부산 데이터를 찾지 못했습니다.")
    df["gu_key"] = df["_gu"].map(norm_gu)
    df["dong_key"] = df["_dong"].map(norm_dong)
    hcol = next((c for c in df.columns if ("시간" in c or c.lower() in ("hour", "tmzon")) and c != dcol), None)
    keys = ["gu_key", "dong_key"]
    vals = ["_float"] + (["_res"] if res_c else [])
    if hcol:  # 시간대별 자료: 시간대 평균 (합산하면 24배가 됨)
        out = df.groupby(keys + [hcol], as_index=False)[vals].sum().groupby(keys, as_index=False)[vals].mean()
        notes.append("시간대별 자료이므로 시간대 평균을 일평균 생활인구로 사용했습니다.")
    else:     # 성별·연령 등 분할 행은 합산
        out = df.groupby(keys, as_index=False)[vals].sum()
    out = out.rename(columns={"_float": "floating_population", "_res": "resident_population"})
    return out, {"month": used, "dongs": int(len(out)), "definition": definition,
                 "has_gu": bool((out["gu_key"] != "").any()), "notes": notes}


# ──────────────────────────────────────────────────────────────
# 4) 결합
# ──────────────────────────────────────────────────────────────
def _attach(base: pd.DataFrame, other: pd.DataFrame, cols, ambiguous_keys: set):
    """base(구+동)에 other를 붙인다. other에 구 정보가 없으면 동명이 겹치는 동은 제외(오결합 방지)."""
    if (other["gu_key"] != "").any():
        return base.merge(other[["gu_key", "dong_key"] + cols], on=["gu_key", "dong_key"], how="left"), []
    o = other.groupby("dong_key", as_index=False)[cols].sum()
    merged = base.merge(o, on="dong_key", how="left")
    amb_mask = merged["dong_key"].isin(ambiguous_keys)
    merged.loc[amb_mask, cols] = np.nan
    return merged, sorted(base.loc[base["dong_key"].isin(ambiguous_keys), "dong"].unique().tolist())


def combine(stores_raw: pd.DataFrame, living_raw: pd.DataFrame, resident_raw: Optional[pd.DataFrame] = None,
            rent_raw: Optional[pd.DataFrame] = None,
            living_month: Optional[str] = None, resident_month: Optional[str] = None):
    """상가 + 생활인구 + 주민등록 인구 (+임대료) → SpotWise 표준 DataFrame, 결합 리포트"""
    st_df, st_info = aggregate_stores(stores_raw)
    lv_df, lv_info = load_living(living_raw, living_month)
    if resident_raw is not None:
        rs_df, rs_info = load_resident(resident_raw, resident_month)
        rs_info["source"] = "행정안전부 주민등록 인구"
    else:   # 같은 생활인구 파일의 주거인구를 거주인구로 사용(같은 통신사 추정 기준이라 규모가 일관됨)
        if "resident_population" not in lv_df.columns:
            raise ValueError("주민등록 파일이 없고 생활인구 파일에도 주거인구 열이 없어 거주인구를 만들 수 없습니다.")
        rs_df = lv_df[["gu_key", "dong_key", "resident_population"]].copy()
        rs_info = {"month": lv_info["month"], "dongs": int(len(rs_df)), "has_gu": lv_info["has_gu"],
                   "source": "생활인구 주거인구(같은 파일)"}

    base = st_df.copy()
    # 같은 동 이름이 여러 구에 있는지(예: 중앙동)
    per_name = base.drop_duplicates(["gu_key", "dong_key"]).groupby("dong_key")["gu_key"].nunique()
    ambiguous = set(per_name[per_name > 1].index)

    base, amb_rs = _attach(base, rs_df, ["resident_population"], ambiguous)
    base, amb_lv = _attach(base, lv_df, ["floating_population"], ambiguous)

    rent_info = None
    if rent_raw is not None:
        rr = _clean_header(rent_raw)
        dcol, gcol = _find(rr, _DONG + ["dong"]), _find(rr, _GU + ["gu"])
        rcol = _find(rr, ["rent_index", "임대료지수"])
        if not (dcol and rcol):
            raise ValueError("임대료 파일에는 동 이름 열과 rent_index(임대료지수) 열이 필요합니다.")
        rr = pd.DataFrame({"gu_key": rr[gcol].map(norm_gu) if gcol else "",
                           "dong_key": rr[dcol].map(norm_dong),
                           "rent_index": _num(rr[rcol])}).dropna()
        base, _ = _attach(base, rr, ["rent_index"], ambiguous)
        rent_info = {"rows": int(len(rr))}
    else:
        base["rent_index"] = np.nan

    dong_level = base.drop_duplicates(["gu_key", "dong_key"])
    n_dong = len(dong_level)
    ok = dong_level.dropna(subset=["resident_population", "floating_population"])
    final = base.dropna(subset=["resident_population", "floating_population"])
    lab = dong_level["dong"] + "(" + dong_level["gu"].astype(str) + ")"
    miss_res = sorted(lab[dong_level["resident_population"].isna()].tolist())
    miss_liv = sorted(lab[dong_level["floating_population"].isna()].tolist())

    warnings = list(lv_info.get("notes", []))
    if rs_info["month"] and lv_info["month"] and rs_info["month"] != lv_info["month"]:
        warnings.append(f"주민등록 인구 기준월({rs_info['month']})과 생활인구 기준월({lv_info['month']})이 다릅니다. 같은 달로 맞추는 것을 권장합니다.")
    if amb_rs or amb_lv:
        warnings.append("서로 다른 구에 같은 이름의 행정동이 있고 인구 파일에 구 정보가 없어 해당 동은 결합에서 제외했습니다: "
                        + ", ".join(sorted(set(amb_rs + amb_lv))))
    if n_dong and len(ok) / n_dong < 0.8:
        warnings.append("결합 성공률이 80% 미만입니다. 행정동 표기(제N동 등)나 기준 연도의 행정동 개편 여부를 확인하세요.")

    out = final[["gu", "dong", "industry", "store_count",
                                    "resident_population", "floating_population", "rent_index"]].copy()
    out["store_count"] = out["store_count"].astype(int)
    out["resident_population"] = out["resident_population"].round().astype(int)
    out["floating_population"] = out["floating_population"].round().astype(int)
    out = out.sort_values(["industry", "gu", "dong"]).reset_index(drop=True)

    report = {
        "built_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "stores": st_info, "resident": rs_info, "living": {k: v for k, v in lv_info.items() if k != "notes"},
        "rent": rent_info,
        "merge": {"store_dongs": int(n_dong), "matched_dongs": int(len(ok)),
                  "coverage": round(len(ok) / n_dong, 4) if n_dong else 0.0,
                  "missing_resident": miss_res[:40], "missing_living": miss_liv[:40],
                  "ambiguous_excluded": sorted(set(amb_rs + amb_lv))},
        "output_rows": int(len(out)),
        "warnings": warnings,
    }
    return out, report


# ──────────────────────────────────────────────────────────────
# 5) 표준 CSV 불러오기
# ──────────────────────────────────────────────────────────────
_ALIASES = {
    "gu": ["gu", "시군구명", "시군구", "자치구", "구군"],
    "dong": ["dong", "행정동명", "행정동", "읍면동명", "읍면동"],
    "industry": ["industry", "업종", "업종명"],
    "store_count": ["store_count", "점포수", "상가수", "업소수"],
    "resident_population": ["resident_population", "거주인구", "주민등록인구", "총인구수"],
    "floating_population": ["floating_population", "생활인구", "일평균생활인구", "유동인구"],
    "rent_index": ["rent_index", "임대료지수"],
}


def load_standard(raw: pd.DataFrame) -> pd.DataFrame:
    df = _clean_header(raw)
    ren = {}
    for tgt, cands in _ALIASES.items():
        if tgt in df.columns:
            continue
        c = _find(df, cands)
        if c:
            ren[c] = tgt
    df = df.rename(columns=ren)
    if {"store_count", "resident_population", "floating_population"} - set(df.columns) or \
       not {"dong", "industry"}.issubset(df.columns):
        raise ValueError("표준 CSV 필수 열: dong, industry, store_count, resident_population, floating_population "
                         "(선택: gu, rent_index). 상가 원본 파일은 '공공데이터 3종 결합' 메뉴로 올려주세요.")
    for c in ("store_count", "resident_population", "floating_population"):
        df[c] = _num(df[c])
    df["rent_index"] = _num(df["rent_index"]) if "rent_index" in df.columns else np.nan
    if "gu" not in df.columns:
        df["gu"] = ""
    df["gu"] = df["gu"].fillna("").astype(str).str.strip()
    df["dong"] = df["dong"].astype(str).str.strip()
    df["industry"] = df["industry"].astype(str).str.strip()
    df = df.dropna(subset=["store_count", "resident_population", "floating_population"])
    df = df[(df.store_count >= 0) & (df.resident_population >= 0) & (df.floating_population >= 0)]
    if df.empty:
        raise ValueError("유효한 행이 없습니다. 숫자 열에 값이 있는지 확인하세요.")
    return df[STD_COLS].reset_index(drop=True)


def demo_frame() -> pd.DataFrame:
    """기능 시연용 가상 데이터(실제 통계 아님). 실제 행정동과 혼동되지 않도록 '예시' 이름 사용."""
    dongs = [("예시구 갑", "예시동 A", 14200, 38500, 1.25), ("예시구 갑", "예시동 B", 9200, 24800, 1.18),
             ("예시구 갑", "예시동 C", 11800, 31200, 1.32), ("예시구 을", "예시동 D", 13400, 21900, 1.10),
             ("예시구 을", "예시동 E", 17600, 28600, 0.95), ("예시구 을", "예시동 F", 15400, 20100, 0.92),
             ("예시구 병", "예시동 G", 12800, 35200, 1.22), ("예시구 병", "예시동 H", 16100, 39800, 1.42),
             ("예시구 병", "예시동 I", 10300, 27700, 1.15), ("예시구 병", "예시동 J", 18800, 30400, 0.90)]
    stores = {"카페": [168, 112, 94, 73, 86, 64, 151, 126, 82, 98],
              "디저트": [61, 78, 43, 29, 35, 24, 54, 57, 31, 32],
              "분식": [83, 35, 42, 31, 54, 39, 75, 48, 26, 63],
              "음식점": [210, 88, 126, 82, 145, 104, 192, 171, 101, 156],
              "소매점": [120, 70, 90, 66, 110, 80, 130, 125, 72, 118]}
    rows = [(g, d, ind, stores[ind][i], r, f, rent)
            for ind in INDUSTRIES for i, (g, d, r, f, rent) in enumerate(dongs)]
    return pd.DataFrame(rows, columns=STD_COLS)


# ──────────────────────────────────────────────────────────────
# 6) 점수화 · 군집화 · 시나리오
# ──────────────────────────────────────────────────────────────
def _norm(s: pd.Series, lo: float, hi: float) -> pd.Series:
    if hi == lo:
        return pd.Series(0.5, index=s.index)
    return ((s - lo) / (hi - lo)).clip(0, 1)


def score(df: pd.DataFrame, industry: str, w_demand=45.0, w_comp=35.0, w_rent=20.0, float_w=0.55):
    """returns (scored DataFrame, ctx dict)"""
    d = df[df["industry"] == industry].copy()
    if d.empty:
        return d, {}
    d["demand_index"] = (d["resident_population"] + float_w * d["floating_population"]) / 1000
    d["competition_pressure"] = d["store_count"] / (d["demand_index"] + 1)
    use_rent = bool(d["rent_index"].notna().all() and d["rent_index"].nunique() > 1)
    wr = w_rent if use_rent else 0.0
    tot = (w_demand + w_comp + wr) or 1.0
    ctx = {"float_w": float_w, "use_rent": use_rent, "w": (w_demand / tot, w_comp / tot, wr / tot),
           "rng_d": (d["demand_index"].min(), d["demand_index"].max()),
           "rng_c": (d["competition_pressure"].min(), d["competition_pressure"].max()),
           "rng_r": (d["rent_index"].min(), d["rent_index"].max()) if use_rent else (0, 0)}
    d["demand_norm"] = _norm(d["demand_index"], *ctx["rng_d"])
    d["competition_norm"] = _norm(d["competition_pressure"], *ctx["rng_c"])
    d["rent_norm"] = _norm(d["rent_index"], *ctx["rng_r"]) if use_rent else 0.0
    wd, wc, wrn = ctx["w"]
    d["fit_score"] = (100 * (wd * d["demand_norm"] + wc * (1 - d["competition_norm"]) +
                             wrn * (1 - d["rent_norm"]))).round(1)
    d["rank"] = d["fit_score"].rank(ascending=False, method="min").astype(int)
    return d.sort_values("fit_score", ascending=False).reset_index(drop=True), ctx


def _level(z: float, hi: str, lo: str, mid: str) -> str:
    return hi if z > 0.35 else lo if z < -0.35 else mid


def cluster(d: pd.DataFrame, ctx: dict, max_k: int = 3) -> pd.DataFrame:
    d = d.copy()
    if len(d) < 3:
        d["cluster"] = "단일 그룹"
        return d
    cols = ["demand_index", "competition_pressure"] + (["rent_index"] if ctx.get("use_rent") else [])
    X = d[cols].replace([np.inf, -np.inf], np.nan).fillna(0)
    Z = StandardScaler().fit_transform(X)
    k = min(max_k, len(d))
    lab = KMeans(n_clusters=k, random_state=42, n_init=10).fit_predict(Z)
    names, used = {}, {}
    for c in range(k):
        z = Z[lab == c].mean(axis=0)
        name = f"{_level(z[0], '수요 높음', '수요 낮음', '수요 보통')} · {_level(z[1], '경쟁 높음', '경쟁 낮음', '경쟁 보통')}"
        used[name] = used.get(name, 0) + 1
        names[c] = name if used[name] == 1 else f"{name} ({used[name]})"
    d["cluster"] = [names[i] for i in lab]
    return d


def scenario_score(row: pd.Series, ctx: dict, pop_delta=0.0, comp_delta=0.0, rent_delta=0.0) -> float:
    """기준 점수와 같은 정규화 범위를 쓰므로 모든 변화가 0%이면 기준 점수와 정확히 일치한다."""
    fl = row["floating_population"] * (1 + pop_delta / 100)
    demand = (row["resident_population"] + ctx["float_w"] * fl) / 1000
    stores = row["store_count"] * (1 + comp_delta / 100)
    comp = stores / (demand + 1)
    dn = _norm(pd.Series([demand]), *ctx["rng_d"]).iloc[0]
    cn = _norm(pd.Series([comp]), *ctx["rng_c"]).iloc[0]
    rn = 0.0
    if ctx["use_rent"]:
        rn = _norm(pd.Series([row["rent_index"] * (1 + rent_delta / 100)]), *ctx["rng_r"]).iloc[0]
    wd, wc, wr = ctx["w"]
    return float(round(100 * (wd * dn + wc * (1 - cn) + wr * (1 - rn)), 1))
