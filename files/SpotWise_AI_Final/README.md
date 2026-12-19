# SpotWise AI

부산 예비 창업자가 **공공데이터(상가정보·생활인구, 선택: 주민등록 인구)** 을 행정동 기준으로 결합해
업종별 입점 후보지를 비교하는 Streamlit 앱입니다. (수업 프로젝트 · 접속 비밀번호 `kmis`)

## 폴더 구성
| 파일 | 설명 |
|---|---|
| `app.py` | Streamlit 앱 |
| `spotwise_core.py` | 데이터 결합 · 점수화 · 군집화 · 시나리오 로직 |
| `build_dataset.py` | 원본 3종 → 표준 데이터 한 번에 결합(명령줄) |
| `data/` | 결합 결과(`spotwise_input.csv`, `DATA_REPORT.json`) 위치 — 있으면 앱이 기본으로 사용 |
| `tests/test_core.py` | 결합·점수 로직 검증(테스트 전용 가상 데이터) |
| `templates/` | 표준 CSV·임대료 CSV 열 구조 예시 |
| `SpotWise_AI_Presentation.pptx/.pdf` | 발표 자료(대본은 슬라이드 노트에 포함) |
| `SpotWise_AI_Project_Report.pdf` · `_Run_Guide.pdf` · `_Python_Code.pdf` | 제출 문서 |

## 1. 실제 데이터 결합
이 저장소의 `data/`에는 **실제 공공데이터를 결합한 결과**(부산 205개 행정동, 2026년 6월 생활인구 + 2026년 6월 상가정보)가 들어 있습니다. 새로 만들려면:
```bash
pip install -r requirements.txt
python build_dataset.py --stores 상가정보.zip --living 생활인구.xlsx --living-month 202606 --out data/spotwise_input.csv
```
- ① 소상공인시장진흥공단 상가(상권)정보: zip 그대로 가능(부산 파일만 골라 읽음)
- ② 부산광역시 생활인구(행정동·연령): csv 또는 xlsx. 주거인구 → 거주인구, 직장+방문 → 유동 인구
- ③ (선택) 행정동별 주민등록 인구 `--resident`: 없으면 ②의 주거인구 사용. 통신사 추정치와 규모가 달라 기본 계산에는 쓰지 않음
- 출력의 **결합 성공률·기준월**은 `data/DATA_REPORT.json`에도 저장됩니다. 앱 사이드바 ‘공공데이터 3종 결합’ 메뉴에 파일을 올려도 같은 결합이 실행됩니다.

## 2. 로컬 실행
```bash
streamlit run app.py     # 비밀번호: kmis
python tests/test_core.py
```

## 3. 온라인 배포 (Streamlit Community Cloud)
1. `data/spotwise_input.csv`, `data/DATA_REPORT.json`을 포함해 GitHub 저장소에 push (원본 대용량 CSV는 제외)
2. https://share.streamlit.io → **Create app** → 저장소 선택, Main file path = `app.py`
3. **Advanced settings → Secrets** 에 `APP_PASSWORD = "kmis"` 입력 (`.streamlit/secrets.toml.example` 참고)
4. Deploy → 발급된 URL을 제출/발표에 사용

## 분석 방법
- 잠재 수요 = (거주인구 + 생활인구(직장+방문) × 0.55) / 1,000
- 경쟁 압력 = 동일 업종 점포 수 / (잠재 수요 + 1)
- 입점 적합도 = 100 × (수요 45% + 경쟁 역점수 35% + 임대료 역점수 20%), 각 항목 min–max 정규화
- 임대료 자료가 없으면 임대료 가중치를 0으로 두고 나머지 두 지표로 재배분
- AI: StandardScaler + K-Means(최대 3유형), 군집 평균으로 ‘수요·경쟁 수준’ 이름 부여
- 사이드바에서 가중치·생활인구 계수 조정, ‘시나리오·민감도’ 탭에서 가중치 4종 순위 비교

## 한계
적합도는 상대 비교 지표이며 매출·창업 성공 예측이 아닙니다. 점포 수는 폐업 위험을, 인구는 구매력을 직접 나타내지 않습니다.
임대료는 별도 자료가 필요합니다. `data/`가 비어 있으면 앱은 기능 확인용 가상 예시로 동작하며 화면에 경고가 표시됩니다.

## 실험용 가상 데모 데이터 (공공데이터 아님)
- `demo_raw/` : 공공데이터와 **같은 열 구조**로 만든 가상 원본 3종(`tools/make_demo_raw.py`로 재생성). 지역명은 ‘가상1구’ 등 명백한 가상 이름입니다.
- `data/spotwise_input.csv` : 위 가상 원본을 `build_dataset.py --synthetic`으로 결합한 결과. 앱은 주황색 ‘실험용 가상 데모 데이터’ 배지와 고지문을 표시합니다.
- 앱 사이드바 ‘공공데이터 3종 결합’에 `demo_raw/` 파일 3개를 올리면 결합 과정을 화면에서 그대로 시연할 수 있습니다.
- **실제 분석으로 전환**: 실제 공공데이터로 `build_dataset.py`를 (`--synthetic` 없이) 실행해 `data/`를 덮어쓰면 배지가 ‘공공데이터 결합’으로 바뀝니다.
