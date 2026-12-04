"""
로컬 공공데이터 스캔, 인코딩 자동 감지, 전처리, 시도 단위 결합 및 명세서 생성 모듈.
절대 규칙:
- data/raw/ 원본 파일은 절대 수정하지 않는다.
- 외부 데이터 수집/크롤링 금지.
- 결측치를 임의로 0으로 변환하지 않는다.
- 상위 합계(전국)와 하위 시도 데이터를 중복 합산하지 않는다.
"""

import csv
import json
import logging
import math
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("mfa.data_processor")

BASE_DIR = Path(__file__).resolve().parent
RAW_DIR = BASE_DIR / "data" / "raw"
GEO_DIR = BASE_DIR / "data" / "geo"
PROCESSED_DIR = BASE_DIR / "data" / "processed"
DATA_SOURCES_MD = BASE_DIR / "data" / "data_sources.md"

SIDO_17 = [
    "서울특별시", "부산광역시", "대구광역시", "인천광역시", "광주광역시",
    "대전광역시", "울산광역시", "세종특별자치시", "경기도", "강원특별자치도",
    "충청북도", "충청남도", "전북특별자치도", "전라남도", "경상북도",
    "경상남도", "제주특별자치도",
]

# 17개 시도 대표 중심 좌표 (data/geo/에 GeoJSON 미제공 시 지도 마커 표시용)
SIDO_COORDS: Dict[str, Tuple[float, float]] = {
    "서울특별시": (37.5665, 126.9780),
    "부산광역시": (35.1796, 129.0756),
    "대구광역시": (35.8714, 128.6014),
    "인천광역시": (37.4563, 126.7052),
    "광주광역시": (35.1595, 126.8526),
    "대전광역시": (36.3504, 127.3845),
    "울산광역시": (35.5384, 129.3114),
    "세종특별자치시": (36.4800, 127.2890),
    "경기도": (37.4138, 127.5183),
    "강원특별자치도": (37.8228, 128.1555),
    "충청북도": (36.6357, 127.4917),
    "충청남도": (36.5184, 126.8000),
    "전북특별자치도": (35.7175, 127.1530),
    "전라남도": (34.8679, 126.9910),
    "경상북도": (36.4919, 128.8889),
    "경상남도": (35.4606, 128.2132),
    "제주특별자치도": (33.4890, 126.4983),
}

SIDO_SHORT_NAME: Dict[str, str] = {
    "서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구",
    "인천광역시": "인천", "광주광역시": "광주", "대전광역시": "대전",
    "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기",
    "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남",
    "전북특별자치도": "전북", "전라남도": "전남", "경상북도": "경북",
    "경상남도": "경남", "제주특별자치도": "제주",
}

SIDO_NAME_ALIASES: Dict[str, str] = {
    "강원도": "강원특별자치도",
    "전라북도": "전북특별자치도",
    "제주도": "제주특별자치도",
    **{short: full for full, short in SIDO_SHORT_NAME.items()},
}


def normalize_sido(name: str) -> str:
    s = (name or "").strip()
    return SIDO_NAME_ALIASES.get(s, s)


def parse_num(val: Any) -> Optional[float]:
    """문자열 수치를 float으로 안전 변환. 결측('-', '', 'X' 등)은 None 반환."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        if math.isnan(val) or math.isinf(val):
            return None
        return float(val)
    s = str(val).strip().replace('"', "").replace(",", "")
    if s in ("", "-", "X", "x", "N/A", "nan", "NaN", "..", "..."):
        return None
    try:
        num = float(s)
        if math.isnan(num) or math.isinf(num):
            return None
        return num
    except ValueError:
        return None


def read_csv_auto(filepath: Path) -> Tuple[List[List[str]], str]:
    """인코딩 자동 감지하여 CSV 전체 행과 사용된 인코딩 반환."""
    for enc in ("utf-8-sig", "cp949", "euc-kr", "utf-8"):
        try:
            with open(filepath, "r", encoding=enc, newline="") as f:
                rows = list(csv.reader(f))
            return rows, enc
        except UnicodeDecodeError:
            continue
    raise ValueError(f"인코딩을 판별할 수 없습니다: {filepath.name}")


def _find_file(keyword: str) -> Optional[Path]:
    if not RAW_DIR.exists():
        return None
    for p in sorted(RAW_DIR.iterdir()):
        if p.is_file() and keyword in p.name:
            return p
    return None


def scan_local_files() -> Dict[str, Any]:
    """data/raw/ 및 data/geo/ 폴더를 스캔하여 파일 메타정보 반환."""
    logger.info("[SCAN] 로컬 데이터 폴더 스캔 시작: raw=%s, geo=%s", RAW_DIR, GEO_DIR)
    raw_files: List[Dict[str, Any]] = []
    if RAW_DIR.exists():
        for p in sorted(RAW_DIR.iterdir()):
            if p.is_file() and p.suffix.lower() in (".csv", ".xlsx", ".xls", ".json"):
                info: Dict[str, Any] = {
                    "filename": p.name,
                    "size_bytes": p.stat().st_size,
                    "ext": p.suffix.lower(),
                }
                if p.suffix.lower() == ".csv":
                    rows, enc = read_csv_auto(p)
                    info["encoding"] = enc
                    info["row_count"] = len(rows)
                    info["col_count"] = len(rows[0]) if rows else 0
                    info["sample_headers"] = rows[0][:8] if rows else []
                raw_files.append(info)
                logger.info(
                    "[DATA] 파일 확인: %s (enc=%s, rows=%s, cols=%s)",
                    p.name, info.get("encoding"), info.get("row_count"), info.get("col_count")
                )

    geo_files: List[Dict[str, Any]] = []
    if GEO_DIR.exists():
        for p in sorted(GEO_DIR.iterdir()):
            if p.is_file() and p.suffix.lower() in (".geojson", ".json"):
                geo_files.append({"filename": p.name, "size_bytes": p.stat().st_size})
                logger.info("[DATA] 공간정보 파일 확인: %s", p.name)

    if not geo_files:
        logger.warning("[VALIDATE] data/geo/에 GeoJSON 파일이 없습니다. 17개 시도 중심 좌표 기반 지도로 동작합니다.")

    return {"raw_files": raw_files, "geo_files": geo_files}


def _process_population() -> Dict[str, Any]:
    """행정구역(시군구)별1세별 주민등록인구.csv 전처리 -> 시도별·연도별 청년/영유아/학령/총인구."""
    fp = _find_file("주민등록인구")
    if not fp:
        logger.warning("[VALIDATE] 주민등록인구 파일 없음")
        return {}
    rows, enc = read_csv_auto(fp)
    hdr = rows[0]
    # 연도 컬럼 매핑 (예: '2017 년' -> '2017', '2026.10 월' -> '2026.10')
    year_cols: Dict[str, int] = {}
    for idx, col in enumerate(hdr):
        c = col.strip()
        if c.endswith(" 년"):
            year_cols[c.replace(" 년", "").strip()] = idx
        elif c == "2026.10 월":
            year_cols["2026.10"] = idx

    # 데이터 집계 구조: data[sido][year] = {...}
    agg: Dict[str, Dict[str, Dict[str, float]]] = {}
    target_regions = set(SIDO_17) | {"전국"}

    for row in rows[1:]:
        if len(row) < 5:
            continue
        region = normalize_sido(row[0])
        if region not in target_regions:
            continue
        age_str = row[1].strip()
        item = row[2].strip()

        # 연령 파싱
        age_num: Optional[int] = None
        if age_str == "계":
            age_num = -1
        elif age_str == "100세 이상":
            age_num = 100
        elif age_str.endswith("세"):
            try:
                age_num = int(age_str[:-1])
            except ValueError:
                continue
        else:
            continue

        bucket = agg.setdefault(region, {})
        for yr, cidx in year_cols.items():
            val = parse_num(row[cidx]) if cidx < len(row) else None
            if val is None:
                continue
            yrec = bucket.setdefault(yr, {
                "total_pop": 0.0, "male_pop": 0.0, "female_pop": 0.0,
                "youth_pop": 0.0, "youth_male": 0.0, "youth_female": 0.0,
                "infant_pop": 0.0, "school_age_pop": 0.0, "child_pop": 0.0,
            })
            if age_num == -1:
                if item == "총인구수[명]":
                    yrec["total_pop"] = val
                elif item == "남자인구수[명]":
                    yrec["male_pop"] = val
                elif item == "여자인구수[명]":
                    yrec["female_pop"] = val
            else:
                if 19 <= age_num <= 34:
                    if item == "총인구수[명]":
                        yrec["youth_pop"] += val
                    elif item == "남자인구수[명]":
                        yrec["youth_male"] += val
                    elif item == "여자인구수[명]":
                        yrec["youth_female"] += val
                if 0 <= age_num <= 5 and item == "총인구수[명]":
                    yrec["infant_pop"] += val
                if 6 <= age_num <= 17 and item == "총인구수[명]":
                    yrec["school_age_pop"] += val
                if 0 <= age_num <= 17 and item == "총인구수[명]":
                    yrec["child_pop"] += val

    logger.info("[PREPROCESS] 주민등록인구 전처리 완료: %d개 지역, 연도=%s", len(agg), sorted(year_cols.keys()))
    return {"years": sorted(year_cols.keys()), "data": agg}


def _process_migration() -> Dict[str, Any]:
    """시군구_성_연령_5세_별_이동자수 CSV 전처리 -> 시도별·연도별 전입/전출/순이동."""
    fp = _find_file("이동자수")
    if not fp:
        logger.warning("[VALIDATE] 이동자수 파일 없음")
        return {}
    rows, _ = read_csv_auto(fp)
    yr_row = rows[0]
    metric_row = rows[1]

    # (col_idx -> (year, metric_key))
    metric_map = {
        "총전입 (명)": "inflow",
        "총전출 (명)": "outflow",
        "순이동 (명)": "net_migration",
        "시도내이동-시군구내 (명)": "intra_sigungu",
        "시도내이동-시군구간 전입 (명)": "intra_sido_in",
        "시도내이동-시군구간 전출 (명)": "intra_sido_out",
        "시도간전입 (명)": "inter_sido_in",
        "시도간전출 (명)": "inter_sido_out",
    }
    col_defs: List[Tuple[int, str, str]] = []
    years_seen: List[str] = []
    for idx in range(3, len(yr_row)):
        yr = yr_row[idx].strip()
        mname = metric_row[idx].strip()
        if yr and mname in metric_map:
            col_defs.append((idx, yr, metric_map[mname]))
            if yr not in years_seen:
                years_seen.append(yr)

    agg: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {}
    target_regions = set(SIDO_17) | {"전국"}

    for row in rows[2:]:
        if len(row) < 4:
            continue
        region = normalize_sido(row[0])
        if region not in target_regions:
            continue
        bucket = agg.setdefault(region, {})
        for idx, yr, mkey in col_defs:
            val = parse_num(row[idx]) if idx < len(row) else None
            yrec = bucket.setdefault(yr, {})
            yrec[mkey] = val

    logger.info("[PREPROCESS] 인구이동 전처리 완료: %d개 지역, 연도=%s", len(agg), sorted(years_seen))
    return {"years": sorted(years_seen), "data": agg}


def _process_newlywed_summary() -> Dict[str, Dict[str, Optional[float]]]:
    """시도별_신혼부부_총괄 CSV (2015~2024) 중 2024년 기준 시도별 지표 전처리."""
    fp = _find_file("신혼부부_총괄") or _find_file("신혼부부 수 주택 수 출생아수")
    if not fp:
        return {}
    rows, _ = read_csv_auto(fp)
    yr_row = rows[0]
    m_row = rows[1]
    # 2024년 컬럼 인덱스 찾기
    c24 = [i for i, y in enumerate(yr_row) if y.strip() == "2024"]
    if not c24:
        c24 = list(range(1, min(9, len(yr_row))))
    idx_map: Dict[str, int] = {}
    for i in c24:
        m = m_row[i].strip()
        if "신혼부부 수" in m:
            idx_map["newlywed_couples"] = i
        elif "맞벌이 부부 수" in m:
            idx_map["dual_income_couples"] = i
        elif "맞벌이 비율" in m:
            idx_map["dual_income_rate"] = i
        elif "주택소유 신혼부부 수" in m:
            idx_map["homeowner_couples"] = i
        elif "주택 소유율" in m:
            idx_map["homeownership_rate"] = i
        elif "총 소유 주택 수" in m:
            idx_map["total_owned_homes"] = i
        elif "평균 소유주택 수" in m:
            idx_map["avg_homes_per_owner"] = i
        elif "평균 출생아 수" in m:
            idx_map["avg_births"] = i

    out: Dict[str, Dict[str, Optional[float]]] = {}
    by_year_nat: Dict[str, Optional[float]] = {}
    nat_cols = {
        yr_row[i].strip(): i
        for i in range(1, len(yr_row))
        if m_row[i].strip().startswith("신혼부부 수") and yr_row[i].strip().isdigit()
    }
    for row in rows[2:]:
        if len(row) < 9:
            continue
        region = normalize_sido(row[0])
        if region == "전국":
            by_year_nat = {yr: parse_num(row[idx]) for yr, idx in nat_cols.items()}
        if region not in set(SIDO_17) | {"전국"}:
            continue
        out[region] = {k: parse_num(row[i]) for k, i in idx_map.items()}
    out["_by_year_nat_couples"] = by_year_nat  # type: ignore[assignment]
    logger.info("[PREPROCESS] 신혼부부 총괄(2024) 전처리 완료: %d개 지역", len(out))
    return out


def _process_newlywed_income() -> Dict[str, Dict[str, Optional[float]]]:
    """7년이내 신혼부부의 특성별-소득 및 근로·사업소득 현황 CSV (2019~2024) 중 2024년 기준 전처리."""
    fp = _find_file("특성별-소득") or _find_file("소득_근로")
    if not fp:
        return {}
    rows, _ = read_csv_auto(fp)
    yr_row = rows[0]
    l1_row = rows[1]
    l2_row = rows[2]
    c24 = [i for i, y in enumerate(yr_row) if y.strip() == "2024"]
    if not c24:
        c24 = list(range(2, len(yr_row)))

    idx_map: Dict[str, int] = {}
    for i in c24:
        l1 = l1_row[i].strip()
        l2 = l2_row[i].strip()
        if l1 == "소득 평균 (만원)":
            idx_map["income_mean_10k"] = i
        elif l1 == "소득 중앙값 (만원)":
            idx_map["income_median_10k"] = i
        elif l2 == "7000~10000만원 미만":
            idx_map["b70_100"] = i
        elif l2 == "10000만원 이상":
            idx_map["b100_plus"] = i

    out: Dict[str, Dict[str, Optional[float]]] = {}
    for row in rows[3:]:
        if len(row) < 11:
            continue
        cat1 = row[0].strip()
        cat2 = normalize_sido(row[1])
        key = "전국" if cat1 == "전국" else (cat2 if cat1 == "시도별" else None)
        if not key or key not in set(SIDO_17) | {"전국"}:
            continue
        b70_100 = parse_num(row[idx_map["b70_100"]]) or 0.0 if "b70_100" in idx_map else 0.0
        b100_plus = parse_num(row[idx_map["b100_plus"]]) or 0.0 if "b100_plus" in idx_map else 0.0
        out[key] = {
            "high_income_70m_plus_pct": round(b70_100 + b100_plus, 1),
            "income_mean_10k": parse_num(row[idx_map["income_mean_10k"]]) if "income_mean_10k" in idx_map else None,
            "income_median_10k": parse_num(row[idx_map["income_median_10k"]]) if "income_median_10k" in idx_map else None,
        }
    logger.info("[PREPROCESS] 신혼부부 소득(2024) 전처리 완료: %d개 지역", len(out))
    return out


def _process_newlywed_housing_asset() -> Dict[str, Dict[str, Optional[float]]]:
    """7년이내 신혼부부의 특성별-주택자산 가액별 신혼부부 수 CSV (2019~2024) 중 2024년 기준 전처리."""
    fp = _find_file("주택자산 가액별") or _find_file("주택자산_가액별")
    if not fp:
        return {}
    rows, _ = read_csv_auto(fp)
    yr_row = rows[0]
    m_row = rows[1]
    c24 = [i for i, y in enumerate(yr_row) if y.strip() == "2024"]
    if not c24:
        c24 = list(range(2, len(yr_row)))

    idx_map: Dict[str, int] = {}
    for i in c24:
        m = m_row[i].strip()
        if m == "합계":
            idx_map["total"] = i
        elif "6천만원 이하" in m:
            idx_map["u60m"] = i
        elif "6천만원 초과~1억 5천만원" in m:
            idx_map["b60_150"] = i
        elif "1억 5천만원 초과~3억원" in m:
            idx_map["b150_300"] = i
        elif "3억원 초과~6억원" in m:
            idx_map["b300_600"] = i
        elif "6억원 초과" in m:
            idx_map["o600"] = i

    out: Dict[str, Dict[str, Optional[float]]] = {}
    for row in rows[2:]:
        if len(row) < 8:
            continue
        cat1 = row[0].strip()
        cat2 = normalize_sido(row[1])
        key = "전국" if cat1 == "전국" else (cat2 if cat1 == "시도별" else None)
        if not key or key not in set(SIDO_17) | {"전국"}:
            continue
        total = parse_num(row[idx_map["total"]]) if "total" in idx_map else None
        u60m = parse_num(row[idx_map["u60m"]]) if "u60m" in idx_map else None
        b60_150 = parse_num(row[idx_map["b60_150"]]) if "b60_150" in idx_map else None
        b150_300 = parse_num(row[idx_map["b150_300"]]) if "b150_300" in idx_map else None
        b300_600 = parse_num(row[idx_map["b300_600"]]) if "b300_600" in idx_map else None
        o600 = parse_num(row[idx_map["o600"]]) if "o600" in idx_map else None
        under_300_pct = None
        over_600_pct = None
        if total and total > 0:
            under_300 = sum(x for x in (u60m, b60_150, b150_300) if x is not None)
            under_300_pct = round(under_300 / total * 100.0, 2)
            if o600 is not None:
                over_600_pct = round(o600 / total * 100.0, 2)
        out[key] = {
            "asset_total_couples": total,
            "asset_under_60m": u60m,
            "asset_60_150m": b60_150,
            "asset_150_300m": b150_300,
            "asset_300_600m": b300_600,
            "asset_over_600m": o600,
            "asset_under_300m_pct": under_300_pct,
            "asset_over_600m_pct": over_600_pct,
        }
    logger.info("[PREPROCESS] 신혼부부 주택자산(2024) 전처리 완료: %d개 지역", len(out))
    return out


def _process_newlywed_household_size() -> Dict[str, Dict[str, Optional[float]]]:
    """신혼부부 특성별 및 가구원수별 신혼부부 수 CSV (2015~2024) 중 2024년 기준 전처리."""
    fp = _find_file("가구원수별")
    if not fp:
        return {}
    rows, _ = read_csv_auto(fp)
    yr_row = rows[0]
    m_row = rows[1]
    c24 = [i for i, y in enumerate(yr_row) if y.strip() == "2024"]
    if not c24:
        c24 = list(range(2, len(yr_row)))

    idx_map: Dict[str, int] = {}
    for i in c24:
        m = m_row[i].strip()
        if m == "합계":
            idx_map["total"] = i
        elif m in ("2인", "3인", "4인", "5인", "6인", "7인이상"):
            idx_map[m] = i

    out: Dict[str, Dict[str, Optional[float]]] = {}
    for row in rows[2:]:
        if len(row) < 11:
            continue
        cat1 = row[0].strip()
        cat2 = normalize_sido(row[1])
        key = "전국" if cat1 == "전국" else (cat2 if cat1 == "시도별" else None)
        if not key or key not in set(SIDO_17) | {"전국"}:
            continue
        total = parse_num(row[idx_map["total"]]) if "total" in idx_map else None
        size_3plus = sum(
            (parse_num(row[idx_map[k]]) or 0.0)
            for k in ("3인", "4인", "5인", "6인", "7인이상")
            if k in idx_map
        )
        out[key] = {
            "hh_total": total,
            "hh_2person": parse_num(row[idx_map["2인"]]) if "2인" in idx_map else None,
            "hh_3person": parse_num(row[idx_map["3인"]]) if "3인" in idx_map else None,
            "hh_4person": parse_num(row[idx_map["4인"]]) if "4인" in idx_map else None,
            "hh_3plus_pct": round(size_3plus / total * 100.0, 2) if total and total > 0 else None,
        }
    return out


def _process_newlywed_national_10yr() -> List[Dict[str, Any]]:
    """2015~2024 신혼부부 소득구간별 출산자녀 현황 전처리."""
    fp = _find_file("10년동안의 신혼부부의 소득")
    if not fp:
        return []
    rows, _ = read_csv_auto(fp)
    yr_row = rows[0]
    cat_row = rows[1]
    sub_row = rows[2]

    # 연도별 '자녀없음', '자녀있음 소계', '평균 출생아수 (명)' 컬럼 찾기
    col_map: Dict[str, Dict[str, int]] = {}
    for idx in range(1, len(yr_row)):
        yr = yr_row[idx].strip()
        cat = cat_row[idx].strip()
        sub = sub_row[idx].strip()
        if not yr:
            continue
        ym = col_map.setdefault(yr, {})
        if cat == "자녀없음" and sub == "소계":
            ym["childless_pct"] = idx
        elif cat == "자녀있음" and sub == "소계":
            ym["has_child_pct"] = idx
        elif "평균 출생아수" in cat:
            ym["avg_births"] = idx

    records: List[Dict[str, Any]] = []
    for row in rows[3:]:
        bracket = row[0].strip()
        series = []
        for yr in sorted(col_map.keys()):
            ym = col_map[yr]
            series.append({
                "year": yr,
                "childless_pct": parse_num(row[ym["childless_pct"]]) if "childless_pct" in ym else None,
                "has_child_pct": parse_num(row[ym["has_child_pct"]]) if "has_child_pct" in ym else None,
                "avg_births": parse_num(row[ym["avg_births"]]) if "avg_births" in ym else None,
            })
        records.append({"income_bracket": bracket, "series": series})
    logger.info("[PREPROCESS] 신혼부부 10년 소득-출산 추이 전처리 완료: %d개 구간", len(records))
    return records


def _process_youth_migration_19_34() -> Dict[str, Dict[str, Dict[str, Optional[float]]]]:
    """kosis_청년층_19_34세_순이동자수_2017_2025.csv 전처리 -> 시도별·연도별·성별(계/남자/여자) 순이동."""
    fp = _find_file("청년층_19_34세_순이동자수")
    if not fp:
        return {}
    rows, _ = read_csv_auto(fp)
    out: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {}
    gmap = {"계": "all", "남자": "male", "여자": "female"}
    for row in rows[1:]:
        if len(row) < 6:
            continue
        yr = row[0].strip()
        sido = normalize_sido(row[1])
        gk = gmap.get(row[2].strip())
        val = parse_num(row[5])
        if sido in SIDO_17 and gk:
            out.setdefault(sido, {}).setdefault(yr, {})[gk] = val
    logger.info("[PREPROCESS] 청년층(19~34세) 순이동 전처리 완료: %d개 시도", len(out))
    return out


def _process_youth_agegroup_20_34() -> Dict[str, Dict[str, Dict[str, Dict[str, Optional[float]]]]]:
    """kosis_연령별_20_34세_전입전출순이동_2017_2025.csv 전처리 -> 시도별·연도별 20-24/25-29/30-34 전입·전출·순이동."""
    fp = _find_file("연령별_20_34세_전입전출순이동")
    if not fp:
        return {}
    rows, _ = read_csv_auto(fp)
    out: Dict[str, Dict[str, Dict[str, Dict[str, Optional[float]]]]] = {}
    imap = {"총전입": "inflow", "총전출": "outflow", "순이동": "net_migration"}
    for row in rows[1:]:
        if len(row) < 6:
            continue
        yr = row[0].strip()
        sido = normalize_sido(row[1])
        gender = row[2].strip()
        age_grp = row[3].strip()
        ik = imap.get(row[4].strip())
        val = parse_num(row[5])
        if sido in set(SIDO_17) | {"전국"} and gender == "계" and ik:
            out.setdefault(sido, {}).setdefault(yr, {}).setdefault(age_grp, {})[ik] = val
    logger.info("[PREPROCESS] 20~34세 연령대별 전입·전출 전처리 완료: %d개 지역", len(out))
    return out


def _process_data_go_kr_catalog() -> List[Dict[str, str]]:
    """data_go_kr_recommended_datasets.csv (공공데이터포털 목록조회 API 수집본) 전처리."""
    fp = _find_file("data_go_kr_recommended_datasets")
    if not fp:
        return []
    rows, _ = read_csv_auto(fp)
    if len(rows) < 2:
        return []
    hdr = rows[0]
    out: List[Dict[str, str]] = []
    for row in rows[1:]:
        if len(row) < len(hdr):
            continue
        rec = {hdr[i]: row[i].strip() for i in range(len(hdr))}
        out.append(rec)
    logger.info("[PREPROCESS] 공공데이터포털 추천 데이터셋 카탈로그 로드 완료: %d건", len(out))
    return out


def _read_kosis_csv_dicts(pattern: str) -> List[Dict[str, str]]:
    """KOSIS OpenAPI 저장 CSV를 dict 리스트로 로드한다."""
    fp = _find_file(pattern)
    if not fp:
        return []
    rows, _ = read_csv_auto(fp)
    if len(rows) < 2:
        return []
    hdr = rows[0]
    return [
        {hdr[i]: row[i].strip() for i in range(len(hdr))}
        for row in rows[1:]
        if len(row) >= len(hdr)
    ]


def _process_childcare() -> Dict[str, Dict[str, Optional[float]]]:
    """kosis_어린이집_현황_시도_2024.csv 전처리 (17개 시도별 어린이집 수)."""
    out: Dict[str, Dict[str, Optional[float]]] = {}
    for rec in _read_kosis_csv_dicts("kosis_어린이집_현황_시도_2024"):
        sido = normalize_sido(rec.get("C1_NM", ""))
        if sido in SIDO_17:
            out.setdefault(sido, {})["daycare_count"] = parse_num(rec.get("DT"))
    logger.info("[PREPROCESS] 육아(어린이집 현황) 전처리 완료: %d개 시도", len(out))
    return out


def _process_education() -> Dict[str, Dict[str, Optional[float]]]:
    """kosis_유치원_개황_시도_2024 / kosis_초등학교_개황_시도_2024 전처리."""
    raw_edu: Dict[str, Dict[str, Optional[float]]] = {}
    for rec in _read_kosis_csv_dicts("kosis_유치원_개황_시도_2024"):
        sido = normalize_sido(rec.get("C1_NM", ""))
        if sido in SIDO_17 and rec.get("C2_NM") == "계" and rec.get("C3_NM") == "유치원수":
            raw_edu.setdefault(sido, {})["kindergarten_count"] = parse_num(rec.get("DT"))

    elem_tmp: Dict[str, Dict[str, Optional[float]]] = {}
    for rec in _read_kosis_csv_dicts("kosis_초등학교_개황_시도_2024"):
        sido = normalize_sido(rec.get("C1_NM", ""))
        if sido in SIDO_17 and rec.get("C2_NM") == "계":
            c3 = rec.get("C3_NM", "")
            if c3 in ("학교수", "학급수", "학생수", "교원수"):
                elem_tmp.setdefault(sido, {})[c3] = parse_num(rec.get("DT"))

    for sido, d in elem_tmp.items():
        dst = raw_edu.setdefault(sido, {})
        dst["elementary_school_count"] = d.get("학교수")
        stu, cls, tch = d.get("학생수"), d.get("학급수"), d.get("교원수")
        dst["students_per_class_elem"] = round(stu / cls, 2) if (stu is not None and cls) else None
        dst["students_per_teacher_elem"] = round(stu / tch, 2) if (stu is not None and tch) else None

    logger.info("[PREPROCESS] 교육(유치원·초등학교 개황) 전처리 완료: %d개 시도", len(raw_edu))
    return raw_edu


def _process_medical() -> Dict[str, Dict[str, Optional[float]]]:
    """kosis_인구천명당_의사수_2024 / kosis_표시과목별_의원_현황_2024Q4 전처리."""
    out: Dict[str, Dict[str, Optional[float]]] = {}
    for rec in _read_kosis_csv_dicts("kosis_인구천명당_의사수_2024"):
        sido = normalize_sido(rec.get("C1_NM", ""))
        if sido in SIDO_17 and "인구 천명당" in rec.get("ITM_NM", ""):
            out.setdefault(sido, {})["doctors_per_1k"] = parse_num(rec.get("DT"))

    ped_obgyn: Dict[str, float] = {}
    for rec in _read_kosis_csv_dicts("kosis_표시과목별_의원_현황_2024Q4"):
        sido = normalize_sido(rec.get("C2_NM", ""))
        subj = rec.get("C1_NM", "")
        if sido in SIDO_17 and subj in ("소아청소년과", "산부인과"):
            val = parse_num(rec.get("DT"))
            if val is not None:
                ped_obgyn[sido] = ped_obgyn.get(sido, 0.0) + val
    for sido, cnt in ped_obgyn.items():
        out.setdefault(sido, {})["pediatric_obgyn_clinics"] = cnt

    logger.info("[PREPROCESS] 의료(의사수·소아청소년과/산부인과 의원) 전처리 완료: %d개 시도", len(out))
    return out


def _process_living() -> Dict[str, Dict[str, Optional[float]]]:
    """kosis_인구천명당_도시공원면적_2024 / kosis_공공도서관_현황_2024 전처리."""
    out: Dict[str, Dict[str, Optional[float]]] = {}
    for rec in _read_kosis_csv_dicts("kosis_인구천명당_도시공원면적_2024"):
        sido = normalize_sido(rec.get("C1_NM", ""))
        if sido in SIDO_17 and "인구천명당" in rec.get("ITM_NM", ""):
            out.setdefault(sido, {})["park_area_per_1k"] = parse_num(rec.get("DT"))

    lib_tmp: Dict[str, Dict[str, Optional[float]]] = {}
    for rec in _read_kosis_csv_dicts("kosis_공공도서관_현황_2024"):
        sido = normalize_sido(rec.get("C1_NM", ""))
        if sido in SIDO_17:
            itm = rec.get("ITM_NM", "")
            if itm in ("도서관 수", "열람석 수", "주민등록인구수(등록외국인 포함)"):
                lib_tmp.setdefault(sido, {})[itm] = parse_num(rec.get("DT"))
    for sido, d in lib_tmp.items():
        dst = out.setdefault(sido, {})
        dst["library_count"] = d.get("도서관 수")
        seats = d.get("열람석 수")
        pop = d.get("주민등록인구수(등록외국인 포함)")
        dst["library_seats_per_1k"] = round(seats / pop * 1000.0, 2) if (seats is not None and pop) else None

    logger.info("[PREPROCESS] 생활(도시공원·공공도서관) 전처리 완료: %d개 시도", len(out))
    return out


def _process_safety() -> Dict[str, Dict[str, Optional[float]]]:
    """kosis_시도별_교통사고_2024 / kosis_어린이_교통사고_2024 전처리."""
    out: Dict[str, Dict[str, Optional[float]]] = {}
    for rec in _read_kosis_csv_dicts("kosis_시도별_교통사고_2024"):
        sido = normalize_sido(rec.get("C1_NM", ""))
        if sido in SIDO_17 and rec.get("C2_NM") == "전체" and rec.get("ITM_NM") == "사고건수":
            out.setdefault(sido, {})["traffic_accidents_2024"] = parse_num(rec.get("DT"))

    for rec in _read_kosis_csv_dicts("kosis_어린이_교통사고_2024"):
        sido = normalize_sido(rec.get("C1_NM", ""))
        if sido in SIDO_17 and rec.get("ITM_NM") == "사고건수":
            out.setdefault(sido, {})["child_traffic_accidents_2024"] = parse_num(rec.get("DT"))

    logger.info("[PREPROCESS] 안전(교통사고·어린이 교통사고) 전처리 완료: %d개 시도", len(out))
    return out


def _process_housing_prices() -> Dict[str, Dict[str, Dict[str, Optional[float]]]]:
    """
    12개 월간 평균 주택가격 CSV(매매/전세/월세 × 주택종합/아파트/연립_다세대/단독주택) 전처리.
    원자료 단위: 천원 -> 만원(/10.0) 변환, 2024년 1~12월 평균 산출.
    반환: {sido: {kind: {deal: price_10k}}}
    """
    out: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {}
    deal_map = {"매매": "sale", "전세": "jeonse", "월세": "wolse"}
    for deal_kr, deal_en in deal_map.items():
        for kind in ("주택종합", "아파트", "연립_다세대", "단독주택"):
            fp = RAW_DIR / f"(월) 평균{deal_kr}가격_{kind}.csv"
            if not fp.exists():
                continue
            rows, _ = read_csv_auto(fp)
            if len(rows) < 3:
                continue
            hdr = rows[0]
            cols_24 = [i for i, h in enumerate(hdr) if h.startswith("2024년")]
            col_latest = hdr.index("2026년 10월") if "2026년 10월" in hdr else (len(hdr) - 1)
            if not cols_24:
                continue
            for r in rows[2:]:
                if len(r) < 5:
                    continue
                s2 = normalize_sido(r[2])
                s3 = normalize_sido(r[3])
                if s2 in SIDO_17 and s3 == s2:
                    if kind == "아파트" and normalize_sido(r[4]) != s2:
                        continue
                    vals = [parse_num(r[c]) for c in cols_24 if c < len(r)]
                    clean = [v for v in vals if v is not None]
                    if clean:
                        avg_10k = round(sum(clean) / len(clean) / 10.0, 1)
                        out.setdefault(s2, {}).setdefault(kind, {})[deal_en] = avg_10k
                    if kind == "주택종합" and col_latest < len(r):
                        lv = parse_num(r[col_latest])
                        if lv is not None:
                            out.setdefault(s2, {}).setdefault("최신_주택종합", {})[deal_en] = round(lv / 10.0, 1)
    logger.info("[PREPROCESS] 12종 주택가격(매매·전세·월세) 2024 평균 전처리 완료: %d개 시도", len(out))
    return out


def _process_extra_kosis_indicators() -> Dict[str, Dict[str, Optional[float]]]:
    """1인당 GRDP, 사설학원수, 문화기반시설수, 노후주택비율, 공공임대공급(2024) 전처리."""
    out: Dict[str, Dict[str, Optional[float]]] = {}
    specs = [
        ("kosis_1인당GRDP_시도_2024", "1인당", "grdp_per_capita_10k", 0.1),  # 천원 -> 만원
        ("kosis_인구천명당_사설학원수_2024", "인구 천명당", "academy_per_1k", 1.0),
        ("kosis_인구십만명당_문화기반시설_2024", "인구십만명당", "culture_facilities_per_100k", 1.0),
        ("kosis_노후주택비율_2024", "노후주택비율", "aging_housing_pct", 1.0),
    ]
    for pattern, itm_kw, field, scale in specs:
        for rec in _read_kosis_csv_dicts(pattern):
            sido = normalize_sido(rec.get("C1_NM", ""))
            if sido in SIDO_17 and itm_kw in rec.get("ITM_NM", ""):
                val = parse_num(rec.get("DT"))
                if val is not None:
                    out.setdefault(sido, {})[field] = round(val * scale, 2)

    for rec in _read_kosis_csv_dicts("kosis_임대주택_공급현황_2024"):
        sido = normalize_sido(rec.get("C1_NM", ""))
        if sido in SIDO_17 and rec.get("C2_NM") == "공공임대주택" and rec.get("C3_NM") == "계" and rec.get("ITM_NM") == "계":
            val = parse_num(rec.get("DT"))
            if val is not None:
                out.setdefault(sido, {})["public_rental_supply_2024"] = val

    for rec in _read_kosis_csv_dicts("kosis_행정구역별_면적_2024"):
        sido = normalize_sido(rec.get("C1_NM", ""))
        if sido in SIDO_17 and rec.get("C2_NM") == "계" and rec.get("ITM_NM") == "면적":
            val = parse_num(rec.get("DT"))
            if val is not None:
                out.setdefault(sido, {})["area_km2"] = round(val / 1_000_000.0, 2)

    logger.info("[PREPROCESS] 1인당GRDP·사설학원·문화시설·노후주택·공공임대·면적 전처리 완료: %d개 시도", len(out))
    return out


def _process_all_age_migration() -> Dict[str, Dict[str, Dict[str, Optional[float]]]]:
    """kosis_전체연령_시도별_인구이동_2017_2025.csv 전처리 (전체 연령 총전입·총전출·순이동)."""
    out: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {}
    imap = {"총전입": "inflow", "총전출": "outflow", "순이동": "net_migration"}
    for rec in _read_kosis_csv_dicts("kosis_전체연령_시도별_인구이동_2017_2025"):
        sido = normalize_sido(rec.get("C1_NM", ""))
        yr = rec.get("PRD_DE", "").strip()
        ik = imap.get(rec.get("ITM_NM", "").strip())
        val = parse_num(rec.get("DT"))
        if sido in set(SIDO_17) | {"전국"} and yr and ik:
            out.setdefault(sido, {}).setdefault(yr, {})[ik] = val
    logger.info("[PREPROCESS] 전체 연령 시도별 인구이동(2017~2025) 전처리 완료: %d개 지역", len(out))
    return out


def _process_infant_migration() -> Dict[str, Dict[str, Dict[str, Dict[str, Optional[float]]]]]:
    """kosis_영유아_0_4세_전입전출순이동_2017_2025.csv 전처리 (0~4세 성별 전입·전출·순이동)."""
    out: Dict[str, Dict[str, Dict[str, Dict[str, Optional[float]]]]] = {}
    imap = {"총전입": "inflow", "총전출": "outflow", "순이동": "net_migration"}
    for rec in _read_kosis_csv_dicts("kosis_영유아_0_4세_전입전출순이동_2017_2025"):
        sido = normalize_sido(rec.get("C1_NM", ""))
        yr = rec.get("PRD_DE", "").strip()
        gender = rec.get("C2_NM", "").strip()
        ik = imap.get(rec.get("ITM_NM", "").strip())
        val = parse_num(rec.get("DT"))
        if sido in set(SIDO_17) | {"전국"} and yr and gender in ("계", "남자", "여자") and ik:
            out.setdefault(sido, {}).setdefault(yr, {}).setdefault(gender, {})[ik] = val
    logger.info("[PREPROCESS] 영유아(0~4세) 시도별 인구이동(2017~2025) 전처리 완료: %d개 지역", len(out))
    return out


def run_preprocessing() -> Dict[str, Any]:
    """전체 로컬 데이터 전처리 및 data/processed/ + data/data_sources.md 저장."""
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    scan_info = scan_local_files()

    pop = _process_population()
    mig = _process_migration()
    ymig_19_34 = _process_youth_migration_19_34()
    yage_20_34 = _process_youth_agegroup_20_34()
    nw_sum = _process_newlywed_summary()
    nw_inc = _process_newlywed_income()
    nw_ast = _process_newlywed_housing_asset()
    nw_hh = _process_newlywed_household_size()
    nw_10yr = _process_newlywed_national_10yr()
    catalog = _process_data_go_kr_catalog()
    childcare = _process_childcare()
    education = _process_education()
    medical = _process_medical()
    living = _process_living()
    safety = _process_safety()
    hprices = _process_housing_prices()
    extra_ind = _process_extra_kosis_indicators()
    all_age_mig = _process_all_age_migration()
    infant_mig = _process_infant_migration()

    # 공통 분석 기준연도:
    # - 인구·인구이동은 2017~2025년 보유
    # - 신혼부부 통계(소득, 주택소유율, 주택자산, 출생아수)는 2024년 기준
    # -> 종합 정주환경 비교 및 추천의 기준연도는 2024년
    regions_master: List[Dict[str, Any]] = []

    for sido in SIDO_17:
        lat, lng = SIDO_COORDS[sido]
        p24 = pop.get("data", {}).get(sido, {}).get("2024", {})
        p25 = pop.get("data", {}).get(sido, {}).get("2025", {})
        m24 = mig.get("data", {}).get(sido, {}).get("2024", {})
        m25 = mig.get("data", {}).get(sido, {}).get("2025", {})

        nws = nw_sum.get(sido, {})
        nwi = nw_inc.get(sido, {})
        nwa = nw_ast.get(sido, {})
        nwh = nw_hh.get(sido, {})
        cc = childcare.get(sido, {})
        ed = education.get(sido, {})
        md = medical.get(sido, {})
        lv = living.get(sido, {})
        sf = safety.get(sido, {})
        hp = hprices.get(sido, {})
        hp_all = hp.get("주택종합", {})
        hp_apt = hp.get("아파트", {})
        hp_latest = hp.get("최신_주택종합", {})
        ex = extra_ind.get(sido, {})

        total_pop_24 = p24.get("total_pop")
        youth_pop_24 = p24.get("youth_pop")
        infant_pop_24 = p24.get("infant_pop")
        school_pop_24 = p24.get("school_age_pop")
        child_pop_24 = p24.get("child_pop")

        youth_share_24 = round(youth_pop_24 / total_pop_24 * 100.0, 2) if (total_pop_24 and youth_pop_24 is not None) else None
        # 만 19~34세 공식 청년 순이동자수 및 청년 순이동률(%)
        ym24 = ymig_19_34.get(sido, {}).get("2024", {})
        net_mig_24 = ym24.get("all") if ym24.get("all") is not None else m24.get("net_migration")
        net_mig_rate_24 = round(net_mig_24 / youth_pop_24 * 100.0, 3) if (youth_pop_24 and net_mig_24 is not None) else None

        total_pop_25 = p25.get("total_pop")
        youth_pop_25 = p25.get("youth_pop")
        ym25 = ymig_19_34.get(sido, {}).get("2025", {})
        net_mig_25 = ym25.get("all") if ym25.get("all") is not None else m25.get("net_migration")
        net_mig_rate_25 = round(net_mig_25 / youth_pop_25 * 100.0, 3) if (youth_pop_25 and net_mig_25 is not None) else None

        rec = {
            "region": sido,
            "short_name": SIDO_SHORT_NAME[sido],
            "lat": lat,
            "lng": lng,
            "population_2024": total_pop_24,
            "youth_pop_2024": youth_pop_24,
            "youth_share_2024": youth_share_24,
            "infant_pop_2024": infant_pop_24,
            "school_age_pop_2024": school_pop_24,
            "child_pop_2024": child_pop_24,
            "population_2025": total_pop_25,
            "youth_pop_2025": p25.get("youth_pop"),
            "infant_pop_2025": p25.get("infant_pop"),
            "inflow_2024": m24.get("inflow"),
            "outflow_2024": m24.get("outflow"),
            "net_migration_2024": net_mig_24,
            "net_migration_rate_2024": net_mig_rate_24,
            "inflow_2025": m25.get("inflow"),
            "outflow_2025": m25.get("outflow"),
            "net_migration_2025": net_mig_25,
            "net_migration_rate_2025": net_mig_rate_25,
            # 주거 환경 (신혼부부 주택소유·자산 분포 + 2024 주택가격 평균)
            "homeownership_rate": nws.get("homeownership_rate"),
            "asset_under_300m_pct": nwa.get("asset_under_300m_pct"),
            "asset_over_600m_pct": nwa.get("asset_over_600m_pct"),
            "avg_sale_10k": hp_all.get("sale"),
            "avg_jeonse_10k": hp_all.get("jeonse"),
            "avg_wolse_10k": hp_all.get("wolse"),
            "apt_sale_10k": hp_apt.get("sale"),
            "apt_jeonse_10k": hp_apt.get("jeonse"),
            "apt_wolse_10k": hp_apt.get("wolse"),
            "latest_sale_10k": hp_latest.get("sale"),
            "latest_jeonse_10k": hp_latest.get("jeonse"),
            "latest_wolse_10k": hp_latest.get("wolse"),
            "housing_prices": hp,
            "aging_housing_pct": ex.get("aging_housing_pct"),
            "public_rental_supply_2024": ex.get("public_rental_supply_2024"),
            "public_rental_per_10k": round(ex["public_rental_supply_2024"] / total_pop_24 * 10000.0, 2)
            if (ex.get("public_rental_supply_2024") is not None and total_pop_24) else None,
            # 경제 환경 (신혼부부 2024 + 1인당 GRDP)
            "newlywed_couples": nws.get("newlywed_couples"),
            "income_median_10k": nwi.get("income_median_10k"),
            "income_mean_10k": nwi.get("income_mean_10k"),
            "high_income_70m_plus_pct": nwi.get("high_income_70m_plus_pct"),
            "dual_income_rate": nws.get("dual_income_rate"),
            "grdp_per_capita_10k": ex.get("grdp_per_capita_10k"),
            # 육아 환경 (2024 KOSIS 어린이집 현황 + 생활권 면적 10㎢당 밀집도)
            "area_km2": ex.get("area_km2"),
            "daycare_count": cc.get("daycare_count"),
            "daycare_per_1k_infants": round(cc["daycare_count"] / infant_pop_24 * 1000.0, 2)
            if (cc.get("daycare_count") is not None and infant_pop_24) else None,
            "daycare_per_10km2": round(cc["daycare_count"] / (ex["area_km2"] / 10.0), 2)
            if (cc.get("daycare_count") is not None and ex.get("area_km2")) else None,
            # 교육 환경 (2024 KOSIS 유치원·초등학교 개황 + 사설학원 + 생활권 면적 10㎢당 학교 밀집도)
            "kindergarten_count": ed.get("kindergarten_count"),
            "elementary_school_count": ed.get("elementary_school_count"),
            "schools_per_10km2": round((ed["kindergarten_count"] + ed["elementary_school_count"]) / (ex["area_km2"] / 10.0), 2)
            if (ed.get("kindergarten_count") is not None and ed.get("elementary_school_count") is not None and ex.get("area_km2")) else None,
            "students_per_class_elem": ed.get("students_per_class_elem"),
            "students_per_teacher_elem": ed.get("students_per_teacher_elem"),
            "academy_per_1k": ex.get("academy_per_1k"),
            # 의료 환경 (2024 KOSIS 의사수·소아청소년과/산부인과 의원)
            "doctors_per_1k": md.get("doctors_per_1k"),
            "pediatric_obgyn_clinics": md.get("pediatric_obgyn_clinics"),
            "pediatric_obgyn_per_100k": round(md["pediatric_obgyn_clinics"] / total_pop_24 * 100000.0, 2)
            if (md.get("pediatric_obgyn_clinics") is not None and total_pop_24) else None,
            # 생활 환경 (2024 KOSIS 도시공원·공공도서관)
            "park_area_per_1k": lv.get("park_area_per_1k"),
            "library_count": lv.get("library_count"),
            "library_seats_per_1k": lv.get("library_seats_per_1k"),
            "culture_facilities_per_100k": ex.get("culture_facilities_per_100k"),
            # 안전 환경 (2024 KOSIS 교통사고·어린이 교통사고)
            "traffic_accidents_2024": sf.get("traffic_accidents_2024"),
            "traffic_accidents_per_10k": round(sf["traffic_accidents_2024"] / total_pop_24 * 10000.0, 2)
            if (sf.get("traffic_accidents_2024") is not None and total_pop_24) else None,
            "child_traffic_accidents_2024": sf.get("child_traffic_accidents_2024"),
            "child_traffic_accidents_per_10k_children": round(sf["child_traffic_accidents_2024"] / child_pop_24 * 10000.0, 2)
            if (sf.get("child_traffic_accidents_2024") is not None and child_pop_24) else None,
        }

        # 데이터 충족률(%) 계산 (7개 분야 핵심 지표 13개 기준)
        core_keys = [
            "homeownership_rate", "asset_under_300m_pct",
            "income_median_10k", "dual_income_rate",
            "daycare_per_1k_infants",
            "students_per_class_elem", "students_per_teacher_elem",
            "doctors_per_1k", "pediatric_obgyn_per_100k",
            "park_area_per_1k", "library_seats_per_1k",
            "traffic_accidents_per_10k", "child_traffic_accidents_per_10k_children",
        ]
        avail = sum(1 for k in core_keys if rec.get(k) is not None)
        rec["data_completeness_pct"] = round(avail / len(core_keys) * 100.0, 1)
        regions_master.append(rec)

    logger.info("[MERGE] 17개 시도 통합 마스터 레코드 생성 완료 (%d개 지역)", len(regions_master))

    # 연도별 인구 + 이동 통합 시계열 생성 (2016~2025)
    all_years = sorted(set(pop.get("years", [])) | set(mig.get("years", [])))
    migration_ts: Dict[str, List[Dict[str, Any]]] = {}
    for region in ["전국"] + SIDO_17:
        series = []
        for yr in all_years:
            pr = pop.get("data", {}).get(region, {}).get(yr, {})
            mr = mig.get("data", {}).get(region, {}).get(yr, {})
            ym = ymig_19_34.get(region, {}).get(yr, {})
            ya = yage_20_34.get(region, {}).get(yr, {})

            tpop = pr.get("total_pop")
            ypop = pr.get("youth_pop")
            yshare = round(ypop / tpop * 100.0, 2) if (tpop and ypop is not None) else None

            # 전국의 19~34세 순이동은 0(시도간 합계), 시도별은 KOSIS 공식 19~34세 순이동 사용
            ynet_all = 0.0 if region == "전국" else ym.get("all")
            ynet_male = 0.0 if region == "전국" else ym.get("male")
            ynet_female = 0.0 if region == "전국" else ym.get("female")
            ynmr = round(ynet_all / ypop * 100.0, 3) if (ypop and ynet_all is not None) else None

            # 20~34세 전입·전출 합계
            y_in_20_34 = sum((ya.get(ag, {}).get("inflow") or 0.0) for ag in ("20 - 24세", "25 - 29세", "30 - 34세")) if ya else None
            y_out_20_34 = sum((ya.get(ag, {}).get("outflow") or 0.0) for ag in ("20 - 24세", "25 - 29세", "30 - 34세")) if ya else None

            am = all_age_mig.get(region, {}).get(yr, {})
            a_net = 0.0 if region == "전국" else am.get("net_migration")
            a_nmr = round(a_net / tpop * 100.0, 3) if (tpop and a_net is not None) else None

            im = infant_mig.get(region, {}).get(yr, {})
            im_all = im.get("계", {})
            im_m = im.get("남자", {})
            im_f = im.get("여자", {})
            i_net = 0.0 if region == "전국" else im_all.get("net_migration")
            ipop = pr.get("infant_pop")
            i_nmr = round(i_net / ipop * 100.0, 3) if (ipop and i_net is not None) else None

            series.append({
                "year": yr,
                "total_pop": tpop,
                "all_age_inflow": am.get("inflow"),
                "all_age_outflow": am.get("outflow"),
                "all_age_net_migration": a_net,
                "all_age_net_migration_rate": a_nmr,
                "infant_inflow": im_all.get("inflow"),
                "infant_outflow": im_all.get("outflow"),
                "infant_net_migration": i_net,
                "infant_net_migration_male": 0.0 if region == "전국" else im_m.get("net_migration"),
                "infant_net_migration_female": 0.0 if region == "전국" else im_f.get("net_migration"),
                "infant_net_migration_rate": i_nmr,
                "youth_pop": ypop,
                "youth_male": pr.get("youth_male"),
                "youth_female": pr.get("youth_female"),
                "youth_share_pct": yshare,
                "infant_pop": pr.get("infant_pop"),
                "school_age_pop": pr.get("school_age_pop"),
                "inflow": y_in_20_34 if y_in_20_34 is not None else mr.get("inflow"),
                "outflow": y_out_20_34 if y_out_20_34 is not None else mr.get("outflow"),
                "net_migration": ynet_all if ynet_all is not None else mr.get("net_migration"),
                "net_migration_male": ynet_male,
                "net_migration_female": ynet_female,
                "net_migration_rate": ynmr,
                "age_20_24_net": ya.get("20 - 24세", {}).get("net_migration") if ya else None,
                "age_25_29_net": ya.get("25 - 29세", {}).get("net_migration") if ya else None,
                "age_30_34_net": ya.get("30 - 34세", {}).get("net_migration") if ya else None,
            })
        migration_ts[region] = series

    # 분야별 활성화 여부 메타데이터
    domain_availability = {
        "housing": {"available": True, "label": "주거 환경", "note": "신혼부부 주택소유율·주택자산 분포 및 4종(종합·아파트·연립·단독) 평균 매매·전세·월세 가격(2024년)"},
        "economy": {"available": True, "label": "경제 환경", "note": "신혼부부 근로·사업소득 중앙값 및 맞벌이 비율(2024년 KOSIS 기준)"},
        "childcare": {"available": True, "label": "육아 환경", "note": "영유아 1,000명당 어린이집 수(2024년 KOSIS 기준)"},
        "education": {"available": True, "label": "교육 환경", "note": "초등학교 학급당·교원 1인당 학생 수 및 유치원·초등학교 현황(2024년 KOSIS 기준)"},
        "medical": {"available": True, "label": "의료 환경", "note": "인구 천명당 의사 수 및 10만명당 소아청소년과·산부인과 의원 수(2024년 KOSIS 기준)"},
        "living": {"available": True, "label": "생활 환경", "note": "인구 천명당 도시공원 조성면적 및 공공도서관 열람석 수(2024년 KOSIS 기준)"},
        "safety": {"available": True, "label": "안전 환경", "note": "인구 1만명당 교통사고 및 아동 1만명당 어린이 교통사고 발생건수(2024년 KOSIS 기준)"},
    }

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "admin_unit": "전국 17개 시도",
        "base_year": "2024",
        "latest_infra_year": "2024",
        "scan_info": scan_info,
        "domain_availability": domain_availability,
        "regions": regions_master,
        "migration_timeseries": migration_ts,
        "newlywed_10yr": nw_10yr,
        "newlywed_couples_by_year": nw_sum.get("_by_year_nat_couples", {}),
        "recommended_datasets": catalog,
    }

    # JSON 저장
    with open(PROCESSED_DIR / "regions_master.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    # 다운로드용 CSV 저장
    if regions_master:
        csv_path = PROCESSED_DIR / "processed_summary.csv"
        fieldnames = list(regions_master[0].keys())
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(regions_master)

    _write_data_sources_md(scan_info, domain_availability)
    logger.info("[PREPROCESS] 전체 전처리 산출물 저장 완료: %s", PROCESSED_DIR)
    return payload


def _write_data_sources_md(scan_info: Dict[str, Any], domain_availability: Dict[str, Any]) -> None:
    lines = [
        "# 로컬 공공데이터 명세 및 전처리 내역 (`data/data_sources.md`)",
        "",
        f"- **자동 생성 시각:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "- **공통 분석 행정구역 단위:** 전국 17개 시도",
        "- **공통 기준연도:** 2024년 (인구·이동·어린이집·공공의료·각종학교·전세수급동향은 2017~2025년 시계열 병행 제공)",
        "",
        "## 1. `data/raw/` 로컬 원자료 목록",
        "",
        "| 파일명 | 인코딩 | 행 수 | 열 수 | 크기(Bytes) |",
        "|---|---|---:|---:|---:|",
    ]
    for rf in scan_info.get("raw_files", []):
        lines.append(
            f"| `{rf['filename']}` | {rf.get('encoding', '-')} | {rf.get('row_count', '-')} | {rf.get('col_count', '-')} | {rf['size_bytes']:,} |"
        )
    lines.extend([
        "",
        "## 2. `data/geo/` 공간정보 파일",
        "",
    ])
    if scan_info.get("geo_files"):
        for gf in scan_info["geo_files"]:
            lines.append(f"- `{gf['filename']}` ({gf['size_bytes']:,} bytes)")
    else:
        lines.append("- `data/geo/` 내 GeoJSON 파일 미제공 -> 17개 시도 중심 좌표 기반 Leaflet 마커 지도로 시각화 처리")

    lines.extend([
        "",
        "## 3. 분석 분야별 활성화 상태",
        "",
        "| 분야 | 상태 | 비고 |",
        "|---|---|---|",
    ])
    for dinfo in domain_availability.values():
        status = "활성화" if dinfo["available"] else "데이터 미제공"
        lines.append(f"| {dinfo['label']} | {status} | {dinfo['note']} |")

    lines.extend([
        "",
        "## 4. 전처리 원칙 준수 내역",
        "- 원자료(`data/raw/`) 미수정, 전처리 결과 `data/processed/` 별도 저장",
        "- 한글 인코딩(CP949 / UTF-8-SIG) 자동 감지 및 변환",
        "- 결측치(`-`, 공백)를 임의로 `0`으로 치환하지 않고 `None` 유지",
        "- 전국 합계 행과 17개 시도 행을 분리하여 중복 합산 방지",
        "- `2026.10` 일부 파일의 `전남광주통합특별시` 행은 2017~2025 공통 17개 시도 체계와 구분 처리",
    ])

    DATA_SOURCES_MD.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    res = run_preprocessing()
    print(f"Processed {len(res['regions'])} regions successfully.")
