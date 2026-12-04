"""
검증된 로컬 공공데이터(regions_master.json) 기반 질의응답 엔진.
임의 추측 없이 실제 전처리된 수치와 분석 엔진 결과만 인용해 답변한다.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

import analysis


SUGGESTED_QUESTIONS: List[str] = [
    "균형형 기준 추천 TOP 5 알려줘",
    "서울과 경기도 비교해줘",
    "전세 3억원으로 가능한 지역은?",
    "2025년 영유아 순유입 1위는 어디야?",
    "T-점수와 주거비 부담률(%)이 뭐야?",
]


def _extract_regions(q: str, regions: List[Dict[str, Any]]) -> List[str]:
    found: List[str] = []
    for r in regions:
        full = r["region"]
        short = r["short_name"]
        if full in q or short in q:
            if full not in found:
                found.append(full)
    return found


def _extract_budget_10k(q: str) -> Optional[float]:
    m = re.search(r"(\d+(?:\.\d+)?)\s*억", q)
    if m:
        return float(m.group(1)) * 10000.0
    m2 = re.search(r"(\d{3,6})\s*만\s*원", q.replace(",", ""))
    if m2:
        return float(m2.group(1))
    return None


def _fmt_num(val: Optional[float], digits: int = 0) -> str:
    if val is None:
        return "데이터 없음"
    if digits == 0:
        return f"{round(val):,}"
    return f"{val:,.{digits}f}"


def _format_region_profile(r: Dict[str, Any], scores: Dict[str, Optional[float]]) -> str:
    lines = [
        f"📍 **{r['region']}** (2024년 공통 기준 · T-점수 평균 50점)",
        f"- **주거·시세:** 주택소유율 `{_fmt_num(r.get('homeownership_rate'), 1)}%` · 주택종합 평균 매매 `{_fmt_num(r.get('avg_sale_10k'))}만원` / 전세 `{_fmt_num(r.get('avg_jeonse_10k'))}만원` / 월세 `{_fmt_num(r.get('avg_wolse_10k'), 1)}만원` (2026.10 최신 전세 `{_fmt_num(r.get('latest_jeonse_10k'))}만원`)",
        f"- **경제:** 신혼부부 소득 중앙값 `{_fmt_num(r.get('income_median_10k'))}만원` · 맞벌이 `{_fmt_num(r.get('dual_income_rate'), 1)}%` · 1인당 GRDP `{_fmt_num(r.get('grdp_per_capita_10k'))}만원`",
        f"- **육아·교육:** 영유아 천명당 어린이집 `{_fmt_num(r.get('daycare_per_1k_infants'), 2)}개` (10㎢당 `{_fmt_num(r.get('daycare_per_10km2'), 2)}개`) · 초등 학급당 `{_fmt_num(r.get('students_per_class_elem'), 2)}명` · 천명당 학원 `{_fmt_num(r.get('academy_per_1k'), 1)}개`",
        f"- **의료·생활·안전:** 천명당 의사 `{_fmt_num(r.get('doctors_per_1k'), 2)}명` · 소아/산부인과(10만명당) `{_fmt_num(r.get('pediatric_obgyn_per_100k'), 2)}개` · 천명당 도시공원 `{_fmt_num(r.get('park_area_per_1k'), 2)}㎡` · 1만명당 교통사고 `{_fmt_num(r.get('traffic_accidents_per_10k'), 2)}건`",
        "- **분야별 T-점수:** " + ", ".join(
            f"{analysis.DOMAIN_LABELS[dk]} `{scores.get(dk, '-')}점`"
            for dk in analysis.DOMAIN_METRICS.keys()
        ),
    ]
    return "\n".join(lines)


def answer_data_question(master: Dict[str, Any], question: str) -> Dict[str, Any]:
    """사용자 질문에 대해 검증된 로컬 통계와 분석 엔진 결과만 기반으로 답변한다."""
    q = (question or "").strip()
    if not q:
        return {
            "answer": "궁금한 지역, 예산, 인구이동, 또는 지표 의미를 입력해 주세요.",
            "suggestions": SUGGESTED_QUESTIONS,
        }

    regions = master.get("regions", [])
    rmap = {r["region"]: r for r in regions}
    all_scores = analysis.compute_all_domain_scores(regions)
    mentioned = _extract_regions(q, regions)

    # 1) 방법론 / 용어 / 출처 질문
    if any(k in q for k in ("t-점수", "t점수", "표준화", "z-score", "z점수")):
        return {
            "answer": (
                "**T-점수(Z-score 표준화)** 는 단위가 서로 다른 7개 분야 지표를 공정하게 비교하기 위해 "
                "전국 17개 시도 평균을 **50점**, 표준편차 1단위를 **12점**으로 환산하고 **15~90점** 범위로 제한한 상대평가 점수입니다.\n"
                "- `50점`: 전국 평균 수준 / `62점 이상`: 상위권 / `38점 이하`: 하위권\n"
                "- 0점·100점 극단 쏠림과 단일 이상치 왜곡을 방지합니다."
            ),
            "suggestions": SUGGESTED_QUESTIONS,
        }

    if any(k in q for k in ("주거비 부담률", "상한선", "rir")):
        return {
            "answer": (
                "**월소득 중 주거비 상한선(주거비 부담률, RIR)** 은 부부 합산 월 실수령액 대비 매달 지출하는 "
                "**대출이자 + 월세**의 비율(%)입니다.\n"
                "- 계산: `(필요 대출금 × 연 금리 ÷ 12 + 월세) ÷ 월 실수령액 × 100`\n"
                "- 국토교통부 주거실태조사 기준 보통 **25~30% 이하**를 안정권으로 봅니다."
            ),
            "suggestions": SUGGESTED_QUESTIONS,
        }

    if any(k in q for k in ("출처", "어떤 데이터", "검증", "2024년 기준", "왜 2024")):
        raw_cnt = len(master.get("scan_info", {}).get("raw_files", []))
        return {
            "answer": (
                f"현재 사이트는 `data/raw`에 저장된 **공식 CSV {raw_cnt}종**을 기반으로 동작합니다.\n"
                "- **출처:** 통계청·KOSIS(신혼부부통계, 인구·인구이동, GRDP, 노후주택, 사설학원, 문화시설), 행안부(주민등록인구), 보건복지부(어린이집), 교육부(유치원·초등), 심평원(의사·의원), 경찰청/도로교통공단(교통사고), 국토부(공공임대·면적), 한국부동산원(매매·전세·월세 시세)\n"
                "- **기준연도:** 7개 분야 전체가 17개 시도에서 공통 확정된 최신 연도가 **2024년**이므로 시점 일관성을 위해 2024년을 공식 비교 기준으로 삼고, 최신 시세(2026.10)와 인구(2025)는 참고용으로 함께 제공합니다."
            ),
            "suggestions": SUGGESTED_QUESTIONS,
        }

    # 2) 예산 기반 가능 지역 질의 (예: "전세 3억으로 가능한 곳")
    budget_10k = _extract_budget_10k(q)
    if budget_10k is not None and any(k in q for k in ("전세", "매매", "예산", "가능", "갈 수", "살 수")):
        htype = "buy" if "매매" in q else "jeonse"
        w = analysis.PRESET_WEIGHTS["balanced"]["weights"]
        res = analysis.recommend_regions(master, weights_raw=w, housing_type=htype, max_budget_10k=budget_10k)
        ok_list = [x for x in res["all_ranked"] if x["meets_budget"]]
        over_list = [x for x in res["all_ranked"] if not x["meets_budget"]]
        label_ht = "매매" if htype == "buy" else "전세"
        top_ok = ", ".join(f"{x['rank']}위 {x['short_name']}({x['total_score']}점)" for x in ok_list[:5]) or "없음"
        over_txt = ", ".join(f"{x['short_name']}(평균 { _fmt_num(x['metrics'].get('avg_sale_10k' if htype=='buy' else 'avg_jeonse_10k')) }만원)" for x in over_list[:5]) or "없음"
        return {
            "answer": (
                f"**{label_ht} 예산 {_fmt_num(budget_10k)}만원** (균형형 가중치·부담률 30% 이하 기준) 분석 결과입니다:\n"
                f"- **예산 충족 지역 ({len(ok_list)}개 시도):** {top_ok}\n"
                f"- **예산 초과 지역 ({len(over_list)}개 시도):** {over_txt}"
            ),
            "suggestions": SUGGESTED_QUESTIONS,
        }

    # 3) 인구이동 / 전국 인구 질의
    if any(k in q for k in ("순유입", "순유출", "인구이동", "전입", "전출", "신혼부부 수", "청년 인구", "영유아 인구")):
        ag = "infant" if "영유아" in q else ("youth" if "청년" in q else "all")
        yr = "2024" if "2024" in q else "2025"
        mig = analysis.analyze_migration(master, year=yr, age_group=ag)
        nat = mig["national_summary"]
        ag_lbl = "영유아(0~4세)" if ag == "infant" else ("청년층(19~34세)" if ag == "youth" else "전체 연령")
        ti = ", ".join(f"{i+1}위 {x['short_name']}(+{_fmt_num(x['net_migration'])}명)" for i, x in enumerate(mig["top_inflow"][:3]))
        to = ", ".join(f"{i+1}위 {x['short_name']}({_fmt_num(x['net_migration'])}명)" for i, x in enumerate(mig["top_outflow"][:3]))
        return {
            "answer": (
                f"📊 **{yr}년 {ag_lbl} 인구·이동 현황 (KOSIS 공식 통계)**\n"
                f"- **전국 현황:** 총인구 `{_fmt_num(nat.get('total_pop'))}명` · 청년(19~34세) `{_fmt_num(nat.get('youth_pop'))}명` · 영유아(0~5세) `{_fmt_num(nat.get('infant_pop'))}명` · 신혼부부({nat.get('newlywed_year')}년) `{_fmt_num(nat.get('latest_newlywed_couples'))}쌍`\n"
                f"- **순유입 TOP 3:** {ti}\n"
                f"- **순유출 TOP 3:** {to}"
            ),
            "suggestions": SUGGESTED_QUESTIONS,
        }

    # 4) 특정 지역 조회 / 비교
    if mentioned:
        blocks = [_format_region_profile(rmap[name], all_scores[name]) for name in mentioned[:3]]
        return {
            "answer": "\n\n".join(blocks),
            "suggestions": SUGGESTED_QUESTIONS,
        }

    # 5) 분야별 순위 / 추천 질의
    preset_key = "balanced"
    if any(k in q for k in ("일자리", "소득", "경제", "grdp")):
        preset_key = "job_focus"
    elif any(k in q for k in ("육아", "어린이집", "교육", "학교", "학원")):
        preset_key = "child_birth"
    elif any(k in q for k in ("주거", "집값", "전세", "월세", "절약")):
        preset_key = "housing_saving"
    elif any(k in q for k in ("의료", "병원", "의사", "소아", "안전", "교통사고")):
        preset_key = "medical_safety"
    elif any(k in q for k in ("생활", "공원", "도서관", "문화")):
        preset_key = "living_focus"

    if any(k in q for k in ("추천", "순위", "1위", "1등", "어디", "좋은", "top", "TOP", "최고")):
        p = analysis.PRESET_WEIGHTS[preset_key]
        res = analysis.recommend_regions(master, weights_raw=p["weights"], max_budget_10k=55000.0)
        lines = [f"🏆 **{p['label']} 기준 추천 TOP 5** (전세 5.5억 기준 · T-점수 가중평균):"]
        for x in res["top5"]:
            status = "예산 충족" if x["meets_budget"] else "한도초과"
            lines.append(
                f"{x['rank']}. **{x['region']}** — `{x['total_score']}점` ({status}) · 평균 전세 `{_fmt_num(x['metrics'].get('avg_jeonse_10k'))}만원`"
            )
        return {
            "answer": "\n".join(lines),
            "suggestions": SUGGESTED_QUESTIONS,
        }

    return {
        "answer": (
            "질문하신 내용에 대해 검증된 데이터 범위 내에서 도와드릴 수 있습니다. "
            "아래와 같이 **지역명(예: 서울, 경기, 세종)**, **예산(예: 전세 3억)**, **인구이동(예: 영유아 순유입)**, "
            "또는 **용어(T-점수, 주거비 부담률)** 를 포함해 질문해 보세요!"
        ),
        "suggestions": SUGGESTED_QUESTIONS,
    }
