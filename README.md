# My Family Assistant (우리 가족 정착도우미)

> **청년 신혼부부를 위한 데이터 기반 맞춤형 정주 지역 선택 서비스**  
> 대학교 경영통계 기말 프로젝트 ('청년의 지역 간 이동')

---

## 1. 프로젝트 개요

청년 신혼부부가 결혼·출산·육아를 계기로 이주할 때 주거, 육아, 교육, 의료, 경제 여건을 분산된 공공데이터가 아닌 **하나의 통계 기반 의사결정 지원 서비스**에서 비교·추천받을 수 있도록 구축한 Flask + Vanilla JS 웹앱입니다.

- **분석 단위:** 전국 17개 시도
- **공통 기준연도:** 2024년 (인구·이동·어린이집·공공의료·각종학교·전세수급동향은 2016~2025년 시계열 병행 제공)
- **원칙:** 외부 크롤링 및 임의 데이터 생성 없이 `data/raw/`에 제공된 실제 로컬 공공데이터만 사용

## 2. 실행 방법

```powershell
# 1. 가상환경 활성화 및 패키지 설치 (최초 1회)
.venv\Scripts\activate
pip install -r requirements.txt

# 2. 데이터 전처리 단독 실행 (선택)
python data_processor.py

# 3. Flask 웹 서버 실행
python app.py
```

브라우저에서 `http://127.0.0.1:5000`으로 접속합니다.

## 3. 테스트 실행

```powershell
.venv\Scripts\python.exe -m pytest tests/test_analysis.py -v
```

## 4. 주요 기능 (3개 탭)

1. **탭 1 — 청년 인구이동 현황:** 17개 시도 순이동 지도(Leaflet), 연도별 전입·전출·청년인구 추이, 순이동률 순위, 2015~2024 신혼부부 소득구간별 출산자녀 추이, Pearson/Spearman 상관관계 분석
2. **탭 2 — 지역별 정주 환경 비교:** 2~5개 시도 다중 선택, 0~100점 최소-최대 정규화 레이더 차트 및 막대그래프, 상세 지표 비교표, 강점/보완점 자동 요약
3. **탭 3 — 우리 가족 맞춤형 지역 추천:** 소득·자금·주거형태·예산·대출금리 시뮬레이션, 가족 유형 프리셋, 분야별 가중치 실시간 정규화, TOP 5 추천 카드, 가중 점수 누적 막대그래프, 민감도 분석

## 5. 폴더 구조

- `app.py` : Flask 서버 및 REST API
- `data_processor.py` : 로컬 CSV 스캔·전처리·결합 및 `data/data_sources.md` 생성
- `analysis.py` : 기술통계, 정규화, 주거비 시뮬레이션, 추천, 상관관계, 민감도 분석
- `templates/index.html`, `static/style.css`, `static/app.js` : 프론트엔드 UI/차트/지도
- `tests/test_analysis.py` : 단위 및 API 통합 테스트
- `submission/` : 14주차·15주차 제출 자료 및 Excel 분석표
