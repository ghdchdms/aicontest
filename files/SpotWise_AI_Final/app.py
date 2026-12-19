# SpotWise AI | 부산 상권 입점 의사결정 지원
# 실행: pip install -r requirements.txt && streamlit run app.py
import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from spotwise_core import (INDUSTRIES, cluster, combine, demo_frame, load_standard, read_csv_auto,
                           read_store_csv, scenario_score, score)

BASE = Path(__file__).parent
DATA_FILE = BASE / "data" / "spotwise_input.csv"
REPORT_FILE = BASE / "data" / "DATA_REPORT.json"

NAVY, TEAL, TEAL_D, SAND, INK, MUTED = "#0B1F33", "#14A89A", "#0E7C72", "#F2B84B", "#14263A", "#64748B"

st.set_page_config(page_title="SpotWise AI", page_icon="📍", layout="wide")

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;500;700;900&display=swap');
html, body, [class*="css"], .stApp {{ font-family: 'Noto Sans KR', sans-serif; }}
.stApp {{ background: #F4F6FA; }}
.block-container {{ padding-top: 1.4rem; max-width: 1380px; }}
.hero {{ background: {NAVY}; border-radius: 20px; padding: 30px 36px; margin-bottom: 18px; color: #fff; }}
.hero .kicker {{ color: {TEAL}; font-weight: 700; letter-spacing: .14em; font-size: .78rem; }}
.hero h1 {{ color: #fff; font-size: 2.2rem; font-weight: 900; margin: 4px 0 6px 0; padding: 0; }}
.hero p {{ color: #B7C6D6; margin: 0; font-size: 1rem; }}
.pill {{ display:inline-block; padding:4px 12px; border-radius:999px; font-size:.78rem; font-weight:700; margin-top:14px; }}
.pill.real {{ background:{TEAL}; color:#fff; }}
.pill.demo {{ background:{SAND}; color:{NAVY}; }}
div[data-testid="stMetric"] {{ background:#fff; border:1px solid #E3E8F0; padding:16px 18px; border-radius:16px;
    box-shadow: 0 1px 2px rgba(11,31,51,.04); }}
div[data-testid="stMetricLabel"] p {{ color:{MUTED}; font-weight:500; }}
div[data-testid="stMetricValue"] {{ color:{INK}; font-weight:900; }}
.insight {{ background:#fff; border:1px solid #E3E8F0; border-radius:16px; padding:16px 20px; margin:14px 0 6px 0; color:{INK}; }}
.insight b {{ color:{TEAL_D}; }}
.card {{ background:#fff; border:1px solid #E3E8F0; border-radius:16px; padding:18px 22px; }}
.muted {{ color:{MUTED}; font-size:.86rem; }}
button[data-baseweb="tab"] {{ font-weight:700; }}
section[data-testid="stSidebar"] {{ background:#fff; border-right:1px solid #E3E8F0; }}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

# ───────────────────────── 접속 비밀번호 ─────────────────────────
def _password() -> str:
    try:
        return str(st.secrets["APP_PASSWORD"])
    except Exception:           # secrets 미설정 시 과제 시연용 기본값
        return "kmis"


def gate() -> bool:
    if st.session_state.get("auth_ok"):
        return True
    st.markdown("<div class='hero'><div class='kicker'>SPOTWISE AI</div><h1>📍 SpotWise AI</h1>"
                "<p>Find the right spot before you invest.</p></div>", unsafe_allow_html=True)
    _, mid, _ = st.columns([1, 1.2, 1])
    with mid:
        with st.form("login"):
            pw = st.text_input("접속 비밀번호", type="password", placeholder="수업 시연용 비밀번호")
            ok = st.form_submit_button("입장", width="stretch")
        if ok:
            if pw == _password():
                st.session_state["auth_ok"] = True
                st.rerun()
            st.error("비밀번호가 올바르지 않습니다.")
    return False


if not gate():
    st.stop()

# ───────────────────────── 데이터 불러오기 ─────────────────────────
@st.cache_data(show_spinner="공공데이터 3종을 행정동 기준으로 결합하는 중…")
def combine_cached(stores_b, living_b, resident_b, rent_b, lm, rm):
    return combine(read_store_csv(stores_b), read_csv_auto(living_b), read_csv_auto(resident_b) if resident_b else None,
                   read_csv_auto(rent_b) if rent_b else None,
                   living_month=lm or None, resident_month=rm or None)


@st.cache_data
def load_default():
    df = load_standard(read_csv_auto(DATA_FILE))
    rep = json.loads(REPORT_FILE.read_text(encoding="utf-8")) if REPORT_FILE.exists() else None
    return df, rep


with st.sidebar:
    st.markdown("### 📍 SpotWise AI")
    st.caption("분석 설정")
    industry = st.selectbox("창업 업종", INDUSTRIES)
    st.markdown("---")
    st.caption("데이터")
    source = st.radio("데이터 소스", ["기본 데이터", "공공데이터 3종 결합", "표준 CSV 업로드"],
                      label_visibility="collapsed")

report, data, mode = None, None, None
try:
    if source == "기본 데이터":
        if DATA_FILE.exists():
            data, report = load_default()
            mode = "demo" if (report and report.get("synthetic")) else "real"
        else:
            data, mode = demo_frame(), "demo"
    elif source == "공공데이터 3종 결합":
        with st.sidebar:
            f_st = st.file_uploader("① 상가(상권)정보 CSV 또는 ZIP", type=["csv", "zip"])
            f_lv = st.file_uploader("② 부산 생활인구 (CSV·엑셀)", type=["csv", "xlsx"])
            f_rs = st.file_uploader("③ (선택) 주민등록 인구 CSV", type=["csv", "xlsx"])
            f_rt = st.file_uploader("④ (선택) 임대료 지수 CSV", type="csv")
            with st.expander("기준월 지정 (선택)"):
                lm = st.text_input("생활인구 기준월 YYYYMM", "")
                rm = st.text_input("주민등록 기준월 YYYYMM", "")
        if f_st and f_lv:
            data, report = combine_cached(f_st.getvalue(), f_lv.getvalue(), f_rs.getvalue() if f_rs else None,
                                          f_rt.getvalue() if f_rt else None, lm.strip(), rm.strip())
            mode = "real"
        else:
            st.markdown("<div class='hero'><div class='kicker'>STEP 1</div><h1>공공데이터를 올려주세요</h1>"
                        "<p>왼쪽에서 ①②(③은 선택) 파일을 올리면 행정동 기준으로 자동 결합해 바로 분석합니다.</p></div>",
                        unsafe_allow_html=True)
            c1, c2, c3 = st.columns(3)
            c1.markdown("<div class='card'><b>① 상가(상권)정보</b><br><span class='muted'>소상공인시장진흥공단 · 부산 파일<br>"
                        "<a href='https://www.data.go.kr/data/15083033/fileData.do'>data.go.kr/15083033</a></span></div>",
                        unsafe_allow_html=True)
            c2.markdown("<div class='card'><b>② 일평균 생활인구</b><br><span class='muted'>부산광역시 · 행정동 단위<br>"
                        "<a href='https://www.data.go.kr/data/15164442/openapi.do'>data.go.kr/15164442</a></span></div>",
                        unsafe_allow_html=True)
            c3.markdown("<div class='card'><b>③ (선택) 주민등록 인구</b><br><span class='muted'>행정안전부 · 행정동 단위<br>"
                        "<a href='https://www.data.go.kr/data/15108065/openapi.do'>data.go.kr/15108065</a></span></div>",
                        unsafe_allow_html=True)
            st.stop()
    else:
        with st.sidebar:
            f_std = st.file_uploader("표준 CSV", type="csv")
            st.caption("필수 열: dong, industry, store_count, resident_population, floating_population · 선택: gu, rent_index")
        if not f_std:
            st.info("왼쪽에서 표준 CSV를 올려주세요. (`build_dataset.py`로 만든 결과 파일)")
            st.stop()
        data, mode = load_standard(read_csv_auto(f_std.getvalue())), "real"
except Exception as e:  # noqa: BLE001
    st.error(f"데이터 처리 오류: {e}")
    st.stop()

data = data.copy()
data["label"] = np.where(data["gu"].astype(str).str.len() > 0,
                         data["dong"] + " (" + data["gu"].astype(str) + ")", data["dong"])

# ───────────────────────── 사이드바: 분석 옵션 ─────────────────────────
with st.sidebar:
    gus = sorted([g for g in data["gu"].unique() if g])
    sel_gus = st.multiselect("구·군 필터", gus, placeholder="전체 (비교 범위를 좁히려면 선택)") if gus else []
    top_n = st.slider("그래프에 표시할 상위 N", 5, 30, 12)
    with st.expander("고급 설정 · 가중치"):
        w_d = st.slider("수요 가중치", 0, 100, 45, 5)
        w_c = st.slider("경쟁 회피 가중치", 0, 100, 35, 5)
        w_r = st.slider("임대료 가중치", 0, 100, 20, 5)
        float_w = st.slider("생활인구 반영 계수", 0.0, 1.0, 0.55, 0.05)
        st.caption("기본값은 프로젝트의 분석 가정입니다. 임대료 자료가 없으면 임대료 가중치는 자동으로 0이 됩니다.")
    st.markdown("---")
    st.caption("수업 프로젝트 시연용 · 비밀번호 kmis")

view = data[data["gu"].isin(sel_gus)] if sel_gus else data
if w_d + w_c + w_r == 0:
    st.error("가중치 합이 0입니다. 하나 이상 올려주세요.")
    st.stop()
result, ctx = score(view, industry, w_d, w_c, w_r, float_w)
if result.empty:
    st.error(f"선택한 조건에서 '{industry}' 데이터가 없습니다.")
    st.stop()
result = cluster(result, ctx)

# ───────────────────────── 헤더 · 출처 배지 ─────────────────────────
if mode == "demo":
    badge = "<span class='pill demo'>⚠ 기능 확인용 예시 데이터 · 실제 통계 아님</span>"
else:
    months = f" · 거주 {report['resident']['month']} / 생활 {report['living']['month']}" if report else ""
    badge = f"<span class='pill real'>✔ 공공데이터 결합{months}</span>"
st.markdown(f"<div class='hero'><div class='kicker'>BUSAN · SITE SELECTION DECISION SUPPORT</div>"
            f"<h1>📍 SpotWise AI</h1><p>Find the right spot before you invest. 부산 예비 창업자를 위한 입점 후보지 비교 도구</p>"
            f"{badge}</div>", unsafe_allow_html=True)
if mode == "demo":
    st.warning("아직 실제 데이터가 연결되지 않아 **기능 확인용 가상 예시**로 동작 중입니다. 아래 점수·순위는 실제 부산 통계가 아닙니다. "
               "사이드바에서 '공공데이터 3종 결합'을 선택하거나 data/spotwise_input.csv를 추가하세요.")

best = result.iloc[0]
m1, m2, m3, m4 = st.columns(4)
m1.metric(f"1위 후보 · {best['gu']}" if best["gu"] else "1위 후보 행정동", best["dong"])
m2.metric("입점 적합도", f"{best['fit_score']:.1f} / 100")
m3.metric(f"{industry} 점포 수", f"{int(best['store_count']):,}개")
m4.metric("잠재 수요 지표", f"{best['demand_index']:.1f}")

gap = (f" 2위 {result.iloc[1]['label']}과(와) {best['fit_score'] - result.iloc[1]['fit_score']:.1f}점 차이입니다."
       if len(result) > 1 else "")
scope = f"선택한 {len(sel_gus)}개 구·군" if sel_gus else "분석 대상 전체"
st.markdown(f"<div class='insight'>📌 {scope} {len(result)}개 행정동 중 <b>{best['label']}</b>이(가) "
            f"<b>{industry}</b> 입점 적합도 <b>{best['fit_score']:.1f}점</b>으로 가장 높습니다.{gap} "
            f"<span class='muted'>(점수는 선택한 범위 안에서의 상대 비교입니다)</span></div>", unsafe_allow_html=True)
if not ctx["use_rent"]:
    st.caption("ℹ️ 임대료 자료가 없어 적합도는 수요·경쟁 두 지표만으로 계산했습니다(가중치 자동 재배분).")

PLOT_FONT = dict(family="Noto Sans KR, sans-serif", color=INK)
t1, t2, t3, t4, t5 = st.tabs(["후보지 비교", "경쟁 구조", "시나리오·민감도", "데이터 결합 리포트", "분석 방법"])

# ───────────────────────── 탭1 ─────────────────────────
with t1:
    st.subheader(f"{industry} 입점 적합도 상위 {min(top_n, len(result))}곳")
    top = result.head(top_n).iloc[::-1]
    fig = go.Figure(go.Bar(
        x=top["fit_score"], y=top["label"], orientation="h", text=top["fit_score"].map("{:.1f}".format),
        textposition="outside", cliponaxis=False,
        marker=dict(color=top["fit_score"], colorscale=[[0, "#BFE6E1"], [1, TEAL_D]]),
        customdata=top[["store_count", "resident_population", "floating_population"]],
        hovertemplate="<b>%{y}</b><br>적합도 %{x:.1f}<br>점포 %{customdata[0]:,}개<br>거주 %{customdata[1]:,}명"
                      "<br>생활 %{customdata[2]:,}명<extra></extra>"))
    fig.update_layout(template="plotly_white", font=PLOT_FONT, height=max(380, 34 * len(top) + 90),
                      margin=dict(l=10, r=40, t=10, b=10), xaxis=dict(range=[0, 108], title="적합도 점수"),
                      yaxis_title=None)
    st.plotly_chart(fig, width="stretch")
    show = result[["rank", "label", "fit_score", "store_count", "resident_population", "floating_population",
                   "demand_index", "competition_pressure", "rent_index", "cluster"]].rename(columns={
        "rank": "순위", "label": "행정동", "fit_score": "적합도", "store_count": "점포 수",
        "resident_population": "거주인구", "floating_population": "생활인구", "demand_index": "잠재 수요",
        "competition_pressure": "경쟁 압력", "rent_index": "임대료 지수", "cluster": "상권 유형"})
    if not ctx["use_rent"]:
        show = show.drop(columns=["임대료 지수"])
    st.dataframe(show, width="stretch", hide_index=True, column_config={
        "적합도": st.column_config.ProgressColumn("적합도", min_value=0, max_value=100, format="%.1f"),
        "점포 수": st.column_config.NumberColumn(format="%d"),
        "거주인구": st.column_config.NumberColumn(format="%d"),
        "생활인구": st.column_config.NumberColumn(format="%d"),
        "잠재 수요": st.column_config.NumberColumn(format="%.1f"),
        "경쟁 압력": st.column_config.NumberColumn(format="%.2f")})
    st.download_button("분석 결과 CSV 다운로드", result.to_csv(index=False).encode("utf-8-sig"),
                       "spotwise_result.csv", "text/csv")

# ───────────────────────── 탭2 ─────────────────────────
with t2:
    st.subheader("잠재 수요 × 경쟁 압력")
    st.caption("왼쪽 위(수요 높고 경쟁 낮음)에 가까울수록 유리한 구조입니다. 색은 K-Means가 묶은 상권 유형입니다.")
    fig2 = px.scatter(result, x="demand_index", y="competition_pressure", size="store_count", color="cluster",
                      hover_name="label", size_max=36,
                      color_discrete_sequence=[TEAL_D, SAND, "#5B7DB1", "#C9556B"],
                      labels={"demand_index": "잠재 수요 지표", "competition_pressure": "경쟁 압력",
                              "cluster": "상권 유형", "store_count": "점포 수"})
    fig2.add_trace(go.Scatter(x=[best["demand_index"]], y=[best["competition_pressure"]], mode="markers+text",
                              text=[f"1위 {best['dong']}"], textposition="top center", showlegend=False,
                              marker=dict(size=10, color=NAVY, symbol="star")))
    fig2.update_layout(template="plotly_white", font=PLOT_FONT, height=480, margin=dict(l=10, r=10, t=10, b=10),
                       legend=dict(orientation="h", y=-0.15))
    st.plotly_chart(fig2, width="stretch")
    summ = (result.groupby("cluster").agg(행정동수=("label", "count"), 평균_수요=("demand_index", "mean"),
                                          평균_경쟁압력=("competition_pressure", "mean"),
                                          평균_적합도=("fit_score", "mean"))
            .round(2).reset_index().rename(columns={"cluster": "상권 유형"}))
    st.dataframe(summ, width="stretch", hide_index=True)
    st.info("군집은 수요·경쟁(·임대료)이 비슷한 동네끼리 묶은 **유형 분류**입니다. 군집 자체의 우열을 뜻하지 않으며, "
            "순위는 적합도 점수를 보세요.")

# ───────────────────────── 탭3 ─────────────────────────
with t3:
    st.subheader("조건이 바뀌면 점수는 어떻게 달라질까?")
    chosen = st.selectbox("분석할 후보지", result["label"].tolist())
    row = result[result["label"] == chosen].iloc[0]
    a, b, c = st.columns(3)
    pop_d = a.slider("생활인구 변화(%)", -50, 100, 0, 5)
    comp_d = b.slider("경쟁 점포 수 변화(%)", -50, 100, 0, 5)
    rent_d = c.slider("임대료 변화(%)", -30, 50, 0, 5, disabled=not ctx["use_rent"])
    new = scenario_score(row, ctx, pop_d, comp_d, rent_d)
    k1, k2 = st.columns(2)
    k1.metric("기준 적합도", f"{row['fit_score']:.1f}")
    k2.metric("가정 시나리오 점수", f"{new:.1f}", delta=f"{new - row['fit_score']:+.1f}점")
    st.caption("가정값 기반 민감도 분석이며 미래 매출이나 창업 성공확률의 예측이 아닙니다. 모든 변화가 0%이면 기준 점수와 같습니다.")

    st.markdown("#### 가중치를 바꿔도 상위권은 유지될까?")
    presets = {"기본 (45/35/20)": (45, 35, 20), "수요 중심 (65/25/10)": (65, 25, 10),
               "경쟁 회피 중심 (25/60/15)": (25, 60, 15), "비용 중심 (25/25/50)": (25, 25, 50)}
    rows, top5_sets = [], []
    for name, w in presets.items():
        s, _ = score(view, industry, *w, float_w)
        rows.append({"가중치 시나리오": name, "1위": s.iloc[0]["label"],
                     "2위": s.iloc[1]["label"] if len(s) > 1 else "-",
                     "3위": s.iloc[2]["label"] if len(s) > 2 else "-"})
        top5_sets.append(set(s.head(5)["label"]))
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    stable = sorted(set.intersection(*top5_sets))
    if stable:
        st.success("4가지 가중치 모두에서 상위 5위 안에 든 안정적 후보: **" + ", ".join(stable) + "**")
    else:
        st.warning("가중치에 따라 상위권이 크게 달라집니다. 단일 순위보다 후보군으로 해석하세요.")
    if not ctx["use_rent"]:
        st.caption("임대료 자료가 없으면 '비용 중심' 시나리오는 임대료 가중치가 0이 되어 수요·경쟁만 반영됩니다.")

# ───────────────────────── 탭4 ─────────────────────────
with t4:
    st.subheader("데이터 결합 리포트")
    if report is None and mode == "demo":
        st.warning("현재는 예시 데이터라 결합 리포트가 없습니다. 공공데이터를 결합하면 기준월·결합 성공률이 여기에 표시됩니다.")
    elif report is None:
        st.info("표준 CSV는 이미 결합된 파일이므로 결합 리포트가 없습니다. 기준월·출처는 원본 자료에서 확인하세요.")
    else:
        m = report["merge"]
        r1, r2, r3, r4 = st.columns(4)
        r1.metric("결합 성공률", f"{m['coverage']:.1%}", help="상가정보의 행정동 중 거주인구·생활인구가 모두 붙은 비율")
        r2.metric("분석 행정동", f"{m['matched_dongs']} / {m['store_dongs']}")
        r3.metric("거주인구 기준월", report["resident"]["month"] or "-")
        r4.metric("생활인구 기준월", report["living"]["month"] or "-")
        st.markdown(f"- **생활인구 정의**: {report['living'].get('definition', '-')}\n"
                    f"- **상가 원본**: 전체 {report['stores']['raw_rows']:,}행 → 부산 {report['stores']['busan_rows']:,}행 → "
                    f"5개 업종 집계 후 행정동 {report['stores']['dongs']}개\n"
                    f"- **임대료**: {'외부 자료 반영' if report.get('rent') else '미반영 (가중치 자동 재배분)'}\n"
                    f"- **생성 시각**: {report['built_at']}")
        for w in report["warnings"]:
            st.warning(w)
        with st.expander("결합되지 않은 행정동 목록"):
            st.write({"주민등록 인구 없음": m["missing_resident"], "생활인구 없음": m["missing_living"],
                      "동명 중복으로 제외": m["ambiguous_excluded"]})

# ───────────────────────── 탭5 ─────────────────────────
with t5:
    st.subheader("지표 정의")
    wd, wc, wr = ctx["w"]
    st.markdown(f"""
**1. 잠재 수요 지표** = (거주인구 + 생활인구 × {float_w:.2f}) ÷ 1,000
거주인구는 주민등록 인구, 생활인구는 *직장·방문 인구*(주거인구 제외)를 써서 이중 계산을 피합니다.

**2. 경쟁 압력** = 동일 업종 점포 수 ÷ (잠재 수요 지표 + 1)

**3. 입점 적합도** = 100 × ( {wd:.0%} × 수요 점수 + {wc:.0%} × 경쟁 역점수 + {wr:.0%} × 임대료 역점수 )
각 점수는 비교 대상 내 최솟값~최댓값으로 0~1 정규화합니다.

**4. AI 군집화** = StandardScaler로 표준화 후 K-Means(최대 3개)로 상권 유형 분류, 군집 평균으로 이름을 붙입니다.

가중치와 생활인구 계수는 프로젝트의 **분석 가정**입니다. 실제 사업성 판단에는 매출·실측 임대료·시간대별 유동·현장조사가 필요합니다.
""")
    st.markdown("**데이터 출처**")
    st.markdown("- [소상공인시장진흥공단 상가(상권)정보](https://www.data.go.kr/data/15083033/fileData.do)\n"
                "- [부산광역시 일평균 생활인구](https://www.data.go.kr/data/15164442/openapi.do)\n"
                "- [행정안전부 행정동별 주민등록 인구](https://www.data.go.kr/data/15108065/openapi.do)")

st.markdown("---")
st.caption("SpotWise AI · Academic prototype · 의사결정 보조 도구이며 창업 성공이나 매출을 보장하지 않습니다.")
