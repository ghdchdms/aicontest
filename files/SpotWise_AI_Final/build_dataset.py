"""
공공데이터 3종을 한 번에 결합해 SpotWise 표준 CSV를 만듭니다.

사용 예
  python build_dataset.py \
      --stores   소상공인시장진흥공단_상가정보_부산.csv \
      --living   부산_생활인구.xlsx \
      [--resident 행정동별_주민등록_인구.csv] \
      --out data/spotwise_input.csv

결과
  data/spotwise_input.csv   앱이 기본으로 불러오는 결합 데이터 (GitHub에 올리세요)
  data/DATA_REPORT.json     기준월·결합 성공률·제외 목록 (발표/보고서 근거 자료)
"""
import argparse
import json
from pathlib import Path

from spotwise_core import combine, read_csv_auto, read_store_csv


def main():
    p = argparse.ArgumentParser(description="SpotWise 공공데이터 결합 도구")
    p.add_argument("--stores", required=True, help="소상공인시장진흥공단 상가(상권)정보 CSV (부산)")
    p.add_argument("--living", required=True, help="부산광역시 생활인구 CSV")
    p.add_argument("--resident", help="(선택) 행정동별 주민등록 인구 CSV. 없으면 생활인구 파일의 주거인구를 거주인구로 사용")
    p.add_argument("--rent", help="(선택) dong, rent_index 열이 있는 임대료 지수 CSV")
    p.add_argument("--living-month", help="생활인구 기준월 YYYYMM (기본: 파일 내 최신월)")
    p.add_argument("--resident-month", help="주민등록 기준월 YYYYMM (기본: 파일 내 최신월)")
    p.add_argument("--out", default="data/spotwise_input.csv")
    a = p.parse_args()

    df, report = combine(
        read_store_csv(a.stores), read_csv_auto(a.living), read_csv_auto(a.resident) if a.resident else None,
        read_csv_auto(a.rent) if a.rent else None,
        living_month=a.living_month, resident_month=a.resident_month)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False, encoding="utf-8-sig")
    (out.parent / "DATA_REPORT.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    m = report["merge"]
    print(f"저장: {out}  ({len(df):,}행)")
    print(f"행정동 결합: {m['matched_dongs']}/{m['store_dongs']} ({m['coverage']:.1%})")
    print(f"기준월: 거주인구 {report["resident"]["month"]} ({report["resident"].get("source","")}) / 생활인구 {report['living']['month']}")
    for w in report["warnings"]:
        print("주의:", w)
    if not a.rent:
        print("안내: 임대료 자료가 없어 적합도는 수요·경쟁 2개 지표(가중치 재배분)로 계산됩니다.")


if __name__ == "__main__":
    main()
