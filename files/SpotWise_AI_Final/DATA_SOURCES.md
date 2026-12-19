# 공식 데이터 출처

| # | 데이터 | 제공기관 | 사용 항목 | 링크 |
|---|---|---|---|---|
| 1 | 상가(상권)정보 | 소상공인시장진흥공단 | 시군구·행정동·업종 → 점포 수 | https://www.data.go.kr/data/15083033/fileData.do |
| 2 | 일평균 생활인구수(행정동, 통신사) | 부산광역시 | 직장·방문 인구 → 유동 인구 | https://www.data.go.kr/data/15164442/openapi.do |
| 3 | 행정동별 주민등록 인구 및 세대현황 | 행정안전부 | 총인구수 → 거주 인구 | https://www.data.go.kr/data/15108065/openapi.do |

보고서·발표 자료에는 사용한 파일의 **기준월**을 함께 적으세요(`data/DATA_REPORT.json`에 자동 기록).
`data/spotwise_input.csv`는 위 1·2번 자료(상가정보 2026-06, 생활인구 2026-06)를 결합한 실제 데이터입니다. 3번은 선택 자료입니다.

## 파일로 받는 경로 (API 인증키 없이)
- 부산 생활인구(연령): https://www.data.go.kr/data/15142760/fileData.do → 제공 링크(부산 빅데이터 혁신플랫폼 data.busan.go.kr)에서 CSV 다운로드. 주거·직장·방문 인구가 10세 단위 연령별 행으로 들어 있음(도구가 합산).
- 주민등록 인구: https://rdoa.jumin.go.kr/openStats/selectConAdmmPpltnHh (행정동별 통반 단위, 시도=부산 선택 후 CSV)
- API 주소를 브라우저에 직접 열면 'NO_OPENAPI_SERVICE_ERROR' 오류가 나는 것이 정상입니다(활용신청·인증키 필요).
