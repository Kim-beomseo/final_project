"""
경영통계 분석 엔진:
- 기술통계 (평균, 중앙값, 표준편차, 사분위수)
- 최소-최대 정규화 (0~100점, 최댓값==최솟값 시 중립 50점)
- 주거비 부담률 및 신혼부부 주택자산 가액 기준 예산 충족 비율 계산
- 가중평균 기반 맞춤형 지역 추천 및 강점/약점 자동 생성
- Pearson / Spearman 상관관계 분석
- 가중치 민감도 분석
"""

import logging
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy import stats

logger = logging.getLogger("mfa.analysis")

# 분야별 세부 지표 정의: (지표키, 방향성: True=높을수록 좋음, False=낮을수록 좋음, 지표명)
DOMAIN_METRICS: Dict[str, List[Tuple[str, bool, str]]] = {
    "housing": [
        ("homeownership_rate", True, "신혼부부 주택 소유율(%)"),
        ("asset_under_300m_pct", True, "3억원 이하 주택자산 비율(%)"),
        ("aging_housing_pct", False, "30년 이상 노후주택 비율(%)"),
        ("public_rental_per_10k", True, "인구 1만명당 공공임대 공급(호)"),
    ],
    "economy": [
        ("income_median_10k", True, "신혼부부 소득 중앙값(만원)"),
        ("dual_income_rate", True, "신혼부부 맞벌이 비율(%)"),
        ("grdp_per_capita_10k", True, "1인당 지역내총생산(만원)"),
    ],
    "childcare": [
        ("daycare_per_1k_infants", True, "영유아 천명당 어린이집 수(개)"),
        ("daycare_per_10km2", True, "생활권 면적(10㎢)당 어린이집 수(개)"),
    ],
    "education": [
        ("students_per_class_elem", False, "초등학교 학급당 학생 수(명)"),
        ("students_per_teacher_elem", False, "초등학교 교원 1인당 학생 수(명)"),
        ("academy_per_1k", True, "인구 천명당 사설학원 수(개)"),
        ("schools_per_10km2", True, "생활권 면적(10㎢)당 유치원·초등학교 수(개)"),
    ],
    "medical": [
        ("doctors_per_1k", True, "인구 천명당 의사 수(명)"),
        ("pediatric_obgyn_per_100k", True, "인구 10만명당 소아·산부인과 의원 수(개)"),
    ],
    "living": [
        ("park_area_per_1k", True, "인구 천명당 도시공원 면적(㎡)"),
        ("library_seats_per_1k", True, "인구 천명당 도서관 열람석 수(석)"),
        ("culture_facilities_per_100k", True, "인구 십만명당 문화기반시설 수(개)"),
    ],
    "safety": [
        ("traffic_accidents_per_10k", False, "인구 1만명당 교통사고 건수(건)"),
        ("child_traffic_accidents_per_10k_children", False, "아동 1만명당 어린이 교통사고 건수(건)"),
    ],
}

DOMAIN_LABELS: Dict[str, str] = {
    "housing": "주거 환경",
    "economy": "경제 환경",
    "childcare": "육아 환경",
    "education": "교육 환경",
    "medical": "의료 환경",
    "living": "생활 환경",
    "safety": "안전 환경",
}

PRESET_WEIGHTS: Dict[str, Dict[str, Any]] = {
    "balanced": {
        "label": "균형형 (현실 정주 가중치)",
        "weights": {
            "housing": 20, "economy": 30, "childcare": 10, "education": 10,
            "medical": 15, "living": 5, "safety": 10,
        },
    },
    "housing_saving": {
        "label": "주거비 절약형 (예시 프리셋)",
        "weights": {
            "housing": 40, "economy": 15, "childcare": 10, "education": 10,
            "medical": 10, "living": 10, "safety": 5,
        },
    },
    "child_birth": {
        "label": "육아·교육 중심형 (예시 프리셋)",
        "weights": {
            "housing": 15, "economy": 10, "childcare": 25, "education": 25,
            "medical": 15, "living": 5, "safety": 5,
        },
    },
    "job_focus": {
        "label": "일자리·소득 중심형 (예시 프리셋)",
        "weights": {
            "housing": 15, "economy": 40, "childcare": 10, "education": 10,
            "medical": 10, "living": 10, "safety": 5,
        },
    },
    "medical_safety": {
        "label": "의료·안전 중심형 (예시 프리셋)",
        "weights": {
            "housing": 15, "economy": 15, "childcare": 10, "education": 10,
            "medical": 25, "living": 5, "safety": 20,
        },
    },
    "living_focus": {
        "label": "생활 편의 중심형 (예시 프리셋)",
        "weights": {
            "housing": 20, "economy": 15, "childcare": 10, "education": 10,
            "medical": 10, "living": 25, "safety": 10,
        },
    },
}


def sanitize_json(obj: Any) -> Any:
    """NaN, Infinity를 None으로 변환하여 JSON 직렬화 안전성 보장."""
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return round(obj, 4)
    if isinstance(obj, (np.floating,)):
        val = float(obj)
        if math.isnan(val) or math.isinf(val):
            return None
        return round(val, 4)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, dict):
        return {k: sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_json(v) for v in obj]
    return obj


def descriptive_stats(values: List[Optional[float]]) -> Dict[str, Optional[float]]:
    """기술통계량(개수, 평균, 중앙값, 표준편차, Q1, Q3, 최솟값, 최댓값) 계산."""
    clean = [float(v) for v in values if v is not None and not (math.isnan(v) or math.isinf(v))]
    if not clean:
        return {"count": 0, "mean": None, "median": None, "std": None, "q1": None, "q3": None, "min": None, "max": None}
    arr = np.array(clean, dtype=float)
    std_val = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
    return {
        "count": int(len(arr)),
        "mean": round(float(np.mean(arr)), 3),
        "median": round(float(np.median(arr)), 3),
        "std": round(std_val, 3),
        "q1": round(float(np.percentile(arr, 25)), 3),
        "q3": round(float(np.percentile(arr, 75)), 3),
        "min": round(float(np.min(arr)), 3),
        "max": round(float(np.max(arr)), 3),
    }


def normalize_series(values: List[Optional[float]], higher_is_better: bool = True) -> List[Optional[float]]:
    """
    Z-score 기반 T-점수 표준화 (평균 50점, 15~90점 클리핑: clip(50 + 12*Z, 15, 90)).
    - 0점·100점 극단 쏠림 및 단일 이상치 왜곡을 완화한다.
    - 표준편차 == 0이면 0 나눗셈 방지를 위해 중립 점수 50.0 부여.
    - 결측(None)은 None 유지.
    """
    valid = [float(v) for v in values if v is not None and not (math.isnan(v) or math.isinf(v))]
    if not valid:
        return [None for _ in values]
    arr = np.array(valid, dtype=float)
    mu = float(np.mean(arr))
    sd = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
    if sd == 0.0:
        return [50.0 if v is not None else None for v in values]
    out: List[Optional[float]] = []
    for v in values:
        if v is None:
            out.append(None)
        else:
            z = (float(v) - mu) / sd
            if not higher_is_better:
                z = -z
            t_score = max(15.0, min(90.0, 50.0 + 12.0 * z))
            out.append(round(t_score, 2))
    return out


def compute_all_domain_scores(regions: List[Dict[str, Any]]) -> Dict[str, Dict[str, Optional[float]]]:
    """
    17개 시도 전체 고정 집합을 기준으로 분야별 세부 지표 정규화 및 분야 점수 산출.
    반환: {region_name: {domain_key: score_or_None}}
    """
    logger.info("[NORMALIZE] %d개 지역 기준 분야별 최소-최대 정규화 수행", len(regions))
    metric_norm: Dict[str, List[Optional[float]]] = {}
    for domain, specs in DOMAIN_METRICS.items():
        for mkey, higher_is_better, _ in specs:
            raw_vals = [r.get(mkey) for r in regions]
            metric_norm[mkey] = normalize_series(raw_vals, higher_is_better)

    scores_by_region: Dict[str, Dict[str, Optional[float]]] = {}
    for idx, r in enumerate(regions):
        rname = r["region"]
        dscores: Dict[str, Optional[float]] = {}
        for domain, specs in DOMAIN_METRICS.items():
            vals = [metric_norm[mkey][idx] for mkey, _, _ in specs if metric_norm[mkey][idx] is not None]
            dscores[domain] = round(sum(vals) / len(vals), 2) if vals else None
        scores_by_region[rname] = dscores
    return scores_by_region


def analyze_housing_budget(
    regions: List[Dict[str, Any]],
    monthly_income_10k: float,
    own_capital_10k: float,
    max_budget_10k: float,
    housing_type: str = "jeonse",
    monthly_rent_10k: float = 0.0,
    annual_interest_rate: float = 4.0,
    max_burden_pct: float = 30.0,
    region_scope: str = "all",
) -> Dict[str, Any]:
    """
    주거 예산 충족 여부, 월평균 대출이자, 주거비 부담률(%) 및
    신혼부부 주택자산 가액 분포 기반 예산 충족 비율 계산.
    """
    if monthly_income_10k < 0 or own_capital_10k < 0 or max_budget_10k < 0 or monthly_rent_10k < 0 or annual_interest_rate < 0:
        raise ValueError("소득, 자금, 예산, 금리는 0 이상의 값이어야 합니다.")

    needed_loan = max(0.0, max_budget_10k - own_capital_10k)
    monthly_interest = round(needed_loan * (annual_interest_rate / 100.0) / 12.0, 2)
    est_monthly_cost = round(monthly_interest + (monthly_rent_10k if housing_type == "wolse" else 0.0), 2)

    if monthly_income_10k > 0:
        burden_pct: Optional[float] = round(est_monthly_cost / monthly_income_10k * 100.0, 2)
        income_warning = None
    else:
        burden_pct = None
        income_warning = "월 실수령액이 0원으로 입력되어 주거비 부담률(%)을 계산할 수 없습니다."

    # 예산 구간(만원)에 따른 신혼부부 주택자산 가액 분포 매칭 비율
    # 원자료 구간: 6천만 이하(6000), 1.5억 이하(15000), 3억 이하(30000), 6억 이하(60000), 6억 초과
    results = []
    for r in regions:
        u300 = r.get("asset_under_300m_pct")
        o600 = r.get("asset_over_600m_pct")
        if u300 is None or o600 is None:
            budget_match_pct = None
        elif max_budget_10k >= 60000:
            budget_match_pct = round(100.0 - o600, 2)
        elif max_budget_10k >= 30000:
            # 3억 이하 + 3~6억 구간의 선형 근사(안내용)
            mid_300_600 = max(0.0, 100.0 - u300 - o600)
            ratio = (max_budget_10k - 30000.0) / 30000.0
            budget_match_pct = round(u300 + mid_300_600 * ratio, 2)
        elif max_budget_10k > 0:
            budget_match_pct = round(u300 * (max_budget_10k / 30000.0), 2)
        else:
            budget_match_pct = 0.0

        avg_sale = r.get("avg_sale_10k")
        avg_jeonse = r.get("avg_jeonse_10k")
        avg_wolse = r.get("avg_wolse_10k")
        over_reasons: List[str] = []
        shortfall_10k: Optional[float] = None

        if max_budget_10k <= 0:
            over_reasons.append("최대 주거 예산이 0만원으로 입력됨")

        if housing_type in ("mae", "buy") and avg_sale is not None:
            price_ok = max_budget_10k >= avg_sale
            if not price_ok:
                shortfall_10k = round(avg_sale - max_budget_10k, 1)
                over_reasons.append(f"매매 예산 초과: 평균 매매가 {avg_sale:,.0f}만원 (예산 대비 {shortfall_10k:,.0f}만원 부족)")
        elif housing_type == "jeonse" and avg_jeonse is not None:
            price_ok = max_budget_10k >= avg_jeonse
            if not price_ok:
                shortfall_10k = round(avg_jeonse - max_budget_10k, 1)
                over_reasons.append(f"전세 예산 초과: 평균 전세가 {avg_jeonse:,.0f}만원 (예산 대비 {shortfall_10k:,.0f}만원 부족)")
        elif housing_type == "wolse" and avg_wolse is not None:
            rent_ok = monthly_rent_10k <= 0 or monthly_rent_10k >= avg_wolse * 0.7
            price_ok = rent_ok and (max_budget_10k > 0)
            if not rent_ok:
                over_reasons.append(f"월세 예산 부족: 지역 평균 월세 {avg_wolse:,.1f}만원 (권장 최소 {avg_wolse * 0.7:,.1f}만원)")
        else:
            price_ok = budget_match_pct is not None and budget_match_pct > 0

        burden_ok = burden_pct is None or burden_pct <= max_burden_pct
        if not burden_ok and burden_pct is not None:
            over_reasons.append(f"주거비 부담률 초과: 예상 {burden_pct:.1f}% > 상한 {max_burden_pct:.0f}%")

        meets_budget = (
            price_ok
            and (budget_match_pct is not None and budget_match_pct > 0)
            and burden_ok
        )
        results.append({
            "region": r["region"],
            "short_name": r["short_name"],
            "budget_match_pct": budget_match_pct,
            "meets_budget": meets_budget,
            "over_budget_reasons": over_reasons,
            "budget_shortfall_10k": shortfall_10k,
            "homeownership_rate": r.get("homeownership_rate"),
            "avg_sale_10k": avg_sale,
            "avg_jeonse_10k": avg_jeonse,
            "avg_wolse_10k": avg_wolse,
        })

    return {
        "housing_type": housing_type,
        "needed_loan_10k": round(needed_loan, 1),
        "monthly_interest_10k": monthly_interest,
        "estimated_monthly_cost_10k": est_monthly_cost,
        "housing_burden_rate_pct": burden_pct,
        "max_burden_pct": max_burden_pct,
        "income_warning": income_warning,
        "regions": results,
        "note": "본 데이터셋에는 아파트 실거래가 금액 원자료가 없어, KOSIS 신혼부부 주택자산 가액 분포(2024) 기반 예산 구간 충족 비율로 산출했습니다.",
    }


def _generate_strengths_weaknesses(
    r: Dict[str, Any],
    dscores: Dict[str, Optional[float]],
    avg_scores: Dict[str, float],
) -> Tuple[List[str], List[str]]:
    valid = [(k, v) for k, v in dscores.items() if v is not None]
    if not valid:
        return [], []
    valid_sorted = sorted(valid, key=lambda x: x[1], reverse=True)
    strengths: List[str] = []
    weaknesses: List[str] = []

    for dk, sc in valid_sorted[:2]:
        avg = avg_scores.get(dk, 50.0)
        label = DOMAIN_LABELS.get(dk, dk)
        if sc >= avg:
            strengths.append(f"{label} 점수 {sc:.1f}점 (17개 시도 평균 {avg:.1f}점 대비 우수)")
    if not strengths:
        dk, sc = valid_sorted[0]
        strengths.append(f"상대적으로 {DOMAIN_LABELS.get(dk, dk)} 점수({sc:.1f}점)가 가장 높음")

    for dk, sc in reversed(valid_sorted[-2:]):
        avg = avg_scores.get(dk, 50.0)
        label = DOMAIN_LABELS.get(dk, dk)
        if sc < avg:
            weaknesses.append(f"{label} 점수 {sc:.1f}점 (17개 시도 평균 {avg:.1f}점 대비 보완 필요)")
    if not weaknesses:
        dk, sc = valid_sorted[-1]
        weaknesses.append(f"상대적으로 {DOMAIN_LABELS.get(dk, dk)} 점수({sc:.1f}점)가 가장 낮음")

    return strengths, weaknesses


def recommend_regions(
    master: Dict[str, Any],
    weights_raw: Dict[str, float],
    preferred_regions: Optional[List[str]] = None,
    monthly_income_10k: float = 550.0,
    own_capital_10k: float = 15000.0,
    max_budget_10k: float = 55000.0,
    housing_type: str = "jeonse",
    monthly_rent_10k: float = 0.0,
    annual_interest_rate: float = 4.0,
    max_burden_pct: float = 30.0,
    region_scope: str = "all",
) -> Dict[str, Any]:
    """사용자 조건과 가중치를 반영한 17개 시도 맞춤형 지역 추천."""
    regions = master["regions"]

    # 가중치 검증: 모두 0이면 차단
    active_weights = {k: float(weights_raw.get(k, 0.0)) for k in DOMAIN_METRICS.keys()}
    for k, v in active_weights.items():
        if v < 0:
            raise ValueError(f"{DOMAIN_LABELS.get(k, k)} 가중치는 0 이상이어야 합니다.")
    weight_sum = sum(active_weights.values())
    if weight_sum <= 0:
        raise ValueError("모든 분야의 중요도가 0입니다. 최소 하나 이상의 분야에 0보다 큰 가중치를 설정해주세요.")

    norm_weights = {k: round(v / weight_sum, 4) for k, v in active_weights.items()}
    logger.info("[WEIGHT] 정규화 가중치: %s", norm_weights)

    budget_info = analyze_housing_budget(
        regions=regions,
        monthly_income_10k=monthly_income_10k,
        own_capital_10k=own_capital_10k,
        max_budget_10k=max_budget_10k,
        housing_type=housing_type,
        monthly_rent_10k=monthly_rent_10k,
        annual_interest_rate=annual_interest_rate,
        max_burden_pct=max_burden_pct,
    )
    budget_by_region = {b["region"]: b for b in budget_info["regions"]}

    all_domain_scores = compute_all_domain_scores(regions)

    # 17개 시도 분야별 평균 점수
    avg_scores: Dict[str, float] = {}
    for dk in DOMAIN_METRICS.keys():
        vals = [all_domain_scores[r["region"]][dk] for r in regions if all_domain_scores[r["region"]][dk] is not None]
        avg_scores[dk] = round(sum(vals) / len(vals), 2) if vals else 50.0

    # 희망 권역 및 희망 지역 필터 (비어있으면 전국 17개 시도 전체 대상)
    capital_set = {"서울특별시", "인천광역시", "경기도"}
    pref_set = set(preferred_regions) if preferred_regions else set()

    ranked: List[Dict[str, Any]] = []
    for r in regions:
        rname = r["region"]
        if region_scope == "capital" and rname not in capital_set:
            continue
        if region_scope == "non_capital" and rname in capital_set:
            continue
        if pref_set and rname not in pref_set:
            continue
        dscores = all_domain_scores[rname]
        binfo = budget_by_region[rname]

        # 가중평균(결측 분야가 있으면 유효 가중치 재정규화)
        w_used = 0.0
        weighted_sum = 0.0
        contributions: Dict[str, float] = {}
        for dk, w in norm_weights.items():
            sc = dscores.get(dk)
            if sc is not None and w > 0:
                contrib = round(sc * w, 2)
                contributions[dk] = contrib
                weighted_sum += sc * w
                w_used += w
            else:
                contributions[dk] = 0.0

        total_score = round(weighted_sum / w_used, 2) if w_used > 0 else 0.0
        strengths, weaknesses = _generate_strengths_weaknesses(r, dscores, avg_scores)

        top_contrib_key = max(contributions, key=lambda k: contributions[k]) if contributions else "housing"
        reason = (
            f"{DOMAIN_LABELS.get(top_contrib_key, top_contrib_key)} 기여도({contributions.get(top_contrib_key, 0):.1f}점)가 가장 높으며, "
            f"신혼부부 소득 중앙값 {r.get('income_median_10k') or '-'}만원, "
            f"주택 소유율 {r.get('homeownership_rate') or '-'}%, 영유아 천명당 어린이집 {r.get('daycare_per_1k_infants') or '-'}개 수준입니다."
        )

        ranked.append({
            "region": rname,
            "short_name": r["short_name"],
            "lat": r["lat"],
            "lng": r["lng"],
            "total_score": total_score,
            "meets_budget": binfo["meets_budget"],
            "over_budget_reasons": binfo["over_budget_reasons"],
            "budget_shortfall_10k": binfo["budget_shortfall_10k"],
            "budget_match_pct": binfo["budget_match_pct"],
            "domain_scores": dscores,
            "weighted_contributions": contributions,
            "strengths": strengths,
            "weaknesses": weaknesses,
            "reason": reason,
            "data_completeness_pct": r["data_completeness_pct"],
            "metrics": {
                "income_median_10k": r.get("income_median_10k"),
                "dual_income_rate": r.get("dual_income_rate"),
                "homeownership_rate": r.get("homeownership_rate"),
                "asset_under_300m_pct": r.get("asset_under_300m_pct"),
                "avg_sale_10k": r.get("avg_sale_10k"),
                "avg_jeonse_10k": r.get("avg_jeonse_10k"),
                "avg_wolse_10k": r.get("avg_wolse_10k"),
                "daycare_per_1k_infants": r.get("daycare_per_1k_infants"),
                "doctors_per_1k": r.get("doctors_per_1k"),
                "park_area_per_1k": r.get("park_area_per_1k"),
            },
        })

    # 한도초과 여부와 무관하게 실제 종합 적합도 점수 내림차순 정렬 (한도초과 사유는 별도 표기)
    ranked.sort(key=lambda x: x["total_score"], reverse=True)
    for idx, item in enumerate(ranked, start=1):
        item["rank"] = idx

    logger.info("[RECOMMEND] 추천 산출 완료: %d개 후보 중 1위=%s (%.2f점)", len(ranked), ranked[0]["region"] if ranked else "-", ranked[0]["total_score"] if ranked else 0)
    return {
        "base_year": master["base_year"],
        "normalized_weights": norm_weights,
        "budget_summary": {
            "housing_type": budget_info["housing_type"],
            "needed_loan_10k": budget_info["needed_loan_10k"],
            "monthly_interest_10k": budget_info["monthly_interest_10k"],
            "estimated_monthly_cost_10k": budget_info["estimated_monthly_cost_10k"],
            "housing_burden_rate_pct": budget_info["housing_burden_rate_pct"],
            "max_burden_pct": budget_info["max_burden_pct"],
            "income_warning": budget_info["income_warning"],
            "note": budget_info["note"],
        },
        "top5": ranked[:5],
        "all_ranked": ranked,
    }


def compare_regions(master: Dict[str, Any], selected_regions: List[str]) -> Dict[str, Any]:
    """2~5개 선택 지역의 정주 환경 지표 및 정규화 점수 비교."""
    if not selected_regions or len(selected_regions) < 2 or len(selected_regions) > 5:
        raise ValueError("비교할 지역은 최소 2개 이상, 최대 5개 이하로 선택해주세요.")

    regions = master["regions"]
    by_name = {r["region"]: r for r in regions}
    missing = [name for name in selected_regions if name not in by_name]
    if missing:
        raise ValueError(f"존재하지 않는 지역이 포함되어 있습니다: {', '.join(missing)}")

    all_domain_scores = compute_all_domain_scores(regions)
    avg_scores: Dict[str, float] = {}
    for dk in DOMAIN_METRICS.keys():
        vals = [all_domain_scores[r["region"]][dk] for r in regions if all_domain_scores[r["region"]][dk] is not None]
        avg_scores[dk] = round(sum(vals) / len(vals), 2) if vals else 50.0

    items = []
    for name in selected_regions:
        r = by_name[name]
        dscores = all_domain_scores[name]
        strengths, weaknesses = _generate_strengths_weaknesses(r, dscores, avg_scores)
        items.append({
            "region": name,
            "short_name": r["short_name"],
            "raw": r,
            "domain_scores": dscores,
            "strengths": strengths,
            "weaknesses": weaknesses,
        })

    return {
        "base_year": master["base_year"],
        "domain_labels": DOMAIN_LABELS,
        "domain_availability": master["domain_availability"],
        "national_avg_scores": avg_scores,
        "items": items,
    }


def analyze_migration(
    master: Dict[str, Any],
    year: str = "2024",
    region_filter: str = "전체",
    gender: str = "all",
    age_group: str = "all",
) -> Dict[str, Any]:
    """탭 1: 지역별 전체 연령 및 청년(만 19~34세) 인구이동·순이동률 분석."""
    ts = master["migration_timeseries"]
    regions = master["regions"]

    # 선택 연도의 17개 시도별 단면 데이터
    cross_section = []
    for r in regions:
        rname = r["region"]
        series = ts.get(rname, [])
        row = next((x for x in series if x["year"] == year), None)
        if not row:
            continue

        if age_group == "all" and row.get("all_age_net_migration") is not None:
            net_val = row.get("all_age_net_migration")
            inflow_val = row.get("all_age_inflow")
            outflow_val = row.get("all_age_outflow")
            nmr_g = row.get("all_age_net_migration_rate")
            ypop_g = row.get("youth_pop")
        elif age_group == "infant" and row.get("infant_net_migration") is not None:
            if gender == "male":
                net_val = row.get("infant_net_migration_male")
            elif gender == "female":
                net_val = row.get("infant_net_migration_female")
            else:
                net_val = row.get("infant_net_migration")
            inflow_val = row.get("infant_inflow")
            outflow_val = row.get("infant_outflow")
            nmr_g = row.get("infant_net_migration_rate")
            ypop_g = row.get("youth_pop")
        else:
            if gender == "male":
                net_val = row.get("net_migration_male")
                ypop_g = row.get("youth_male")
            elif gender == "female":
                net_val = row.get("net_migration_female")
                ypop_g = row.get("youth_female")
            else:
                net_val = row.get("net_migration")
                ypop_g = row.get("youth_pop")
            inflow_val = row.get("inflow")
            outflow_val = row.get("outflow")
            nmr_g = round(net_val / ypop_g * 100.0, 3) if (ypop_g and net_val is not None) else None

        cross_section.append({
            "region": rname,
            "short_name": r["short_name"],
            "lat": r["lat"],
            "lng": r["lng"],
            "year": year,
            "gender": gender,
            "age_group": age_group,
            "total_pop": row.get("total_pop"),
            "youth_pop": ypop_g,
            "youth_male": row.get("youth_male"),
            "youth_female": row.get("youth_female"),
            "youth_share_pct": row.get("youth_share_pct"),
            "infant_pop": row.get("infant_pop"),
            "inflow": inflow_val,
            "outflow": outflow_val,
            "net_migration": net_val,
            "net_migration_male": row.get("net_migration_male"),
            "net_migration_female": row.get("net_migration_female"),
            "net_migration_rate": nmr_g,
            "age_20_24_net": row.get("age_20_24_net"),
            "age_25_29_net": row.get("age_25_29_net"),
            "age_30_34_net": row.get("age_30_34_net"),
            "newlywed_couples": r.get("newlywed_couples"),
            "avg_births": r.get("avg_births"),
        })

    valid_net = [x for x in cross_section if x["net_migration"] is not None]
    top_inflow = sorted(valid_net, key=lambda x: x["net_migration"], reverse=True)[:5]
    top_outflow = sorted(valid_net, key=lambda x: x["net_migration"])[:5]

    selected_series_key = "전국" if region_filter in ("전체", "전국", "") else region_filter
    selected_series = ts.get(selected_series_key, ts.get("전국", []))

    net_rates = [x["net_migration_rate"] for x in cross_section]
    youth_shares = [x["youth_share_pct"] for x in cross_section]

    nat_row = next((x for x in ts.get("전국", []) if x["year"] == year), {})
    nw_by_yr = master.get("newlywed_couples_by_year", {})
    nw_yr_val = nw_by_yr.get(year)
    latest_nw_yr = max(nw_by_yr.keys()) if nw_by_yr else None
    latest_nw_val = nw_by_yr.get(latest_nw_yr) if latest_nw_yr else None

    return {
        "year": year,
        "region_filter": selected_series_key,
        "gender": gender,
        "national_summary": {
            "total_pop": nat_row.get("total_pop"),
            "youth_pop": nat_row.get("youth_pop"),
            "infant_pop": nat_row.get("infant_pop"),
            "newlywed_couples": nw_yr_val,
            "newlywed_year": year if nw_yr_val is not None else latest_nw_yr,
            "latest_newlywed_couples": latest_nw_val,
        },
        "cross_section": cross_section,
        "top_inflow": top_inflow,
        "top_outflow": top_outflow,
        "timeseries": selected_series,
        "newlywed_10yr": master.get("newlywed_10yr", []),
        "summary_stats": {
            "net_migration_rate": descriptive_stats(net_rates),
            "youth_share_pct": descriptive_stats(youth_shares),
        },
        "data_notes": {
            "migration_scope": "KOSIS Open API(DT_1B26002) 청년층(만 19~34세) 공식 순이동자수 및 20~34세 전입·전출(DT_1B26001_A04), 주민등록 1세별 인구(만 19~34세)를 결합해 산출했습니다.",
            "unavailable": ["전입 사유별 이동", "전출지-전입지 간 OD 이동 경로"],
        },
    }


def analyze_correlation(master: Dict[str, Any]) -> Dict[str, Any]:
    """정주 환경 지표와 청년 인구비중 / 순이동률 간 Pearson & Spearman 상관계수 분석 (n=17 시도)."""
    regions = master["regions"]
    targets = [
        ("net_migration_rate_2024", "청년(만 19~34세) 순이동률(2024, %)"),
        ("youth_share_2024", "청년(만 19~34세) 인구 비중(2024, %)"),
    ]
    features = [
        ("income_median_10k", "신혼부부 소득 중앙값(만원)"),
        ("dual_income_rate", "신혼부부 맞벌이 비율(%)"),
        ("homeownership_rate", "신혼부부 주택 소유율(%)"),
        ("asset_under_300m_pct", "3억원 이하 주택자산 비율(%)"),
        ("daycare_per_1k_infants", "영유아 천명당 어린이집 수(개)"),
        ("doctors_per_1k", "인구 천명당 의사 수(명)"),
        ("park_area_per_1k", "인구 천명당 도시공원 면적(㎡)"),
    ]

    pairs = []
    for tkey, tlabel in targets:
        for fkey, flabel in features:
            xs, ys = [], []
            for r in regions:
                xv, yv = r.get(fkey), r.get(tkey)
                if xv is not None and yv is not None:
                    xs.append(float(xv))
                    ys.append(float(yv))
            if len(xs) >= 3 and np.std(xs) > 0 and np.std(ys) > 0:
                pr, pp = stats.pearsonr(xs, ys)
                sr, sp = stats.spearmanr(xs, ys)
                pairs.append({
                    "target_key": tkey,
                    "target_label": tlabel,
                    "feature_key": fkey,
                    "feature_label": flabel,
                    "n": len(xs),
                    "pearson_r": round(float(pr), 4),
                    "pearson_p": round(float(pp), 4),
                    "spearman_rho": round(float(sr), 4),
                    "spearman_p": round(float(sp), 4),
                })

    return {
        "sample_unit": "전국 17개 시도",
        "period": "2024년 기준",
        "caution": "상관계수는 두 변수 간의 선형/단조 관련성을 나타내며 인과관계를 의미하지 않습니다.",
        "correlations": pairs,
    }


def analyze_sensitivity(
    master: Dict[str, Any],
    base_weights: Dict[str, float],
    target_domain: str = "housing",
) -> Dict[str, Any]:
    """특정 분야 가중치 변화(10%, 25%, 40%, 60%)에 따른 TOP 5 순위 변화 민감도 분석."""
    if target_domain not in DOMAIN_METRICS:
        raise ValueError(f"알 수 없는 분야입니다: {target_domain}")

    scenarios = [10, 25, 40, 60]
    other_domains = [k for k in DOMAIN_METRICS.keys() if k != target_domain]
    other_base_sum = sum(max(0.0, float(base_weights.get(k, 10.0))) for k in other_domains)

    results = []
    for w_target in scenarios:
        rem = 100.0 - w_target
        w_dict = {target_domain: float(w_target)}
        for k in other_domains:
            if other_base_sum > 0:
                w_dict[k] = rem * (max(0.0, float(base_weights.get(k, 10.0))) / other_base_sum)
            else:
                w_dict[k] = rem / len(other_domains)
        rec = recommend_regions(master, weights_raw=w_dict)
        results.append({
            "target_weight_pct": w_target,
            "top5": [
                {"rank": item["rank"], "region": item["region"], "short_name": item["short_name"], "total_score": item["total_score"]}
                for item in rec["top5"]
            ],
        })

    return {
        "target_domain": target_domain,
        "target_label": DOMAIN_LABELS[target_domain],
        "scenarios": results,
    }
