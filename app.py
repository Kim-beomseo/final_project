"""
My Family Assistant (우리 가족 정착도우미) - Flask 백엔드 서버.
"""

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, send_file

import analysis
import chatbot
import data_processor

load_dotenv()

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(name)s] %(levelname)s %(message)s",
)
logger = logging.getLogger("mfa.app")

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False

BASE_DIR = Path(__file__).resolve().parent
PROCESSED_MASTER_PATH = data_processor.PROCESSED_DIR / "regions_master.json"
PROCESSED_CSV_PATH = data_processor.PROCESSED_DIR / "processed_summary.csv"

_MASTER_CACHE: Dict[str, Any] = {}


def get_master_data(force_reload: bool = False) -> Dict[str, Any]:
    global _MASTER_CACHE
    if _MASTER_CACHE and not force_reload:
        return _MASTER_CACHE
    if PROCESSED_MASTER_PATH.exists() and not force_reload:
        logger.info("[DATA] 전처리 캐시 로드: %s", PROCESSED_MASTER_PATH)
        with open(PROCESSED_MASTER_PATH, "r", encoding="utf-8") as f:
            _MASTER_CACHE = json.load(f)
        return _MASTER_CACHE
    logger.info("[DATA] 로컬 원자료 전처리 실행 중...")
    _MASTER_CACHE = data_processor.run_preprocessing()
    return _MASTER_CACHE


def ok_response(data: Any, status_code: int = 200):
    return jsonify({"ok": True, "data": analysis.sanitize_json(data)}), status_code


def error_response(message: str, status_code: int = 400):
    logger.warning("[ERROR] %s (status=%d)", message, status_code)
    return jsonify({"ok": False, "error": message}), status_code


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/health", methods=["GET"])
def health():
    master = get_master_data()
    return ok_response({
        "status": "healthy",
        "data_loaded": bool(master.get("regions")),
        "region_count": len(master.get("regions", [])),
        "raw_file_count": len(master.get("scan_info", {}).get("raw_files", [])),
        "geo_file_count": len(master.get("scan_info", {}).get("geo_files", [])),
        "base_year": master.get("base_year"),
    })


@app.route("/api/metadata", methods=["GET"])
def api_metadata():
    logger.info("[REQUEST] GET /api/metadata")
    master = get_master_data()
    return ok_response({
        "admin_unit": master.get("admin_unit"),
        "base_year": master.get("base_year"),
        "latest_infra_year": master.get("latest_infra_year"),
        "generated_at": master.get("generated_at"),
        "scan_info": master.get("scan_info"),
        "domain_availability": master.get("domain_availability"),
        "domain_labels": analysis.DOMAIN_LABELS,
        "domain_metrics": {
            dk: [{"key": k, "higher_is_better": hb, "label": lbl} for k, hb, lbl in specs]
            for dk, specs in analysis.DOMAIN_METRICS.items()
        },
        "presets": analysis.PRESET_WEIGHTS,
        "api_keys_status": [
            {"name": "KOSIS 국가통계포털 OpenAPI", "configured": bool(os.getenv("KOSIS_API_KEY"))},
            {"name": "공공데이터포털 목록조회 API (data.go.kr)", "configured": bool(os.getenv("DATA_GO_KR_API_KEY"))},
        ],
    })


@app.route("/api/filters", methods=["GET"])
def api_filters():
    logger.info("[REQUEST] GET /api/filters")
    master = get_master_data()
    ts_sample = master.get("migration_timeseries", {}).get("전국", [])
    years = [row["year"] for row in ts_sample if row.get("year") and row.get("year") != "2026.10"]
    return ok_response({
        "years": years,
        "default_year": "2025",
        "regions": [r["region"] for r in master.get("regions", [])],
        "housing_types": [
            {"key": "jeonse", "label": "전세"},
            {"key": "wolse", "label": "월세"},
            {"key": "buy", "label": "매매"},
        ],
        "domains": [
            {"key": dk, "label": analysis.DOMAIN_LABELS[dk]}
            for dk in analysis.DOMAIN_METRICS.keys()
        ],
    })


@app.route("/api/regions", methods=["GET"])
def api_regions():
    logger.info("[REQUEST] GET /api/regions")
    master = get_master_data()
    return ok_response({"regions": master.get("regions", [])})


@app.route("/api/catalog", methods=["GET"])
def api_catalog():
    logger.info("[REQUEST] GET /api/catalog")
    master = get_master_data()
    return ok_response({"datasets": master.get("recommended_datasets", [])})


@app.route("/api/map", methods=["GET"])
def api_map():
    year = request.args.get("year", "2024")
    age_group = request.args.get("age_group", "all")
    logger.info("[REQUEST] GET /api/map year=%s age_group=%s", year, age_group)
    master = get_master_data()
    mig = analysis.analyze_migration(master, year=year, region_filter="전체", age_group=age_group)

    geo_files = master.get("scan_info", {}).get("geo_files", [])
    geojson = None
    if geo_files:
        gpath = data_processor.GEO_DIR / geo_files[0]["filename"]
        if gpath.exists():
            with open(gpath, "r", encoding="utf-8") as f:
                geojson = json.load(f)

    return ok_response({
        "has_geojson": geojson is not None,
        "geojson": geojson,
        "year": year,
        "points": mig["cross_section"],
    })


@app.route("/api/migration", methods=["POST"])
def api_migration():
    body = request.get_json(silent=True) or {}
    year = str(body.get("year", "2024"))
    region = str(body.get("region", "전체"))
    gender = str(body.get("gender", "all"))
    age_group = str(body.get("age_group", "all"))
    logger.info("[REQUEST] POST /api/migration year=%s region=%s gender=%s age_group=%s", year, region, gender, age_group)
    master = get_master_data()
    result = analysis.analyze_migration(master, year=year, region_filter=region, gender=gender, age_group=age_group)
    logger.info("[RESPONSE] /api/migration 완료 (%d개 시도)", len(result["cross_section"]))
    return ok_response(result)


@app.route("/api/region/compare", methods=["POST"])
def api_region_compare():
    body = request.get_json(silent=True) or {}
    selected = body.get("regions", [])
    logger.info("[REQUEST] POST /api/region/compare regions=%s", selected)
    master = get_master_data()
    try:
        result = analysis.compare_regions(master, selected)
    except ValueError as exc:
        return error_response(str(exc), 400)
    logger.info("[RESPONSE] /api/region/compare 완료 (%d개 지역)", len(result["items"]))
    return ok_response(result)


@app.route("/api/region/recommend", methods=["POST"])
def api_region_recommend():
    body = request.get_json(silent=True) or {}
    weights = body.get("weights", {})
    preferred = body.get("preferred_regions") or []
    # 개인 소득/자금 원수치는 로그에 직접 기록하지 않음
    logger.info("[REQUEST] POST /api/region/recommend preferred_count=%d housing_type=%s", len(preferred), body.get("housing_type", "jeonse"))
    master = get_master_data()
    try:
        result = analysis.recommend_regions(
            master=master,
            weights_raw=weights,
            preferred_regions=preferred,
            monthly_income_10k=float(body.get("monthly_income_10k", 550.0)),
            own_capital_10k=float(body.get("own_capital_10k", 15000.0)),
            max_budget_10k=float(body.get("max_budget_10k", 55000.0)),
            housing_type=str(body.get("housing_type", "jeonse")),
            monthly_rent_10k=float(body.get("monthly_rent_10k", 0.0)),
            annual_interest_rate=float(body.get("annual_interest_rate", 4.0)),
            max_burden_pct=float(body.get("max_burden_pct", 30.0)),
            region_scope=str(body.get("region_scope", "all")),
        )
    except (ValueError, TypeError) as exc:
        return error_response(str(exc), 400)
    logger.info("[RESPONSE] /api/region/recommend 완료 (후보=%d)", len(result["all_ranked"]))
    return ok_response(result)


@app.route("/api/housing/budget", methods=["POST"])
def api_housing_budget():
    body = request.get_json(silent=True) or {}
    logger.info("[REQUEST] POST /api/housing/budget housing_type=%s", body.get("housing_type", "jeonse"))
    master = get_master_data()
    try:
        result = analysis.analyze_housing_budget(
            regions=master["regions"],
            monthly_income_10k=float(body.get("monthly_income_10k", 550.0)),
            own_capital_10k=float(body.get("own_capital_10k", 15000.0)),
            max_budget_10k=float(body.get("max_budget_10k", 55000.0)),
            housing_type=str(body.get("housing_type", "jeonse")),
            monthly_rent_10k=float(body.get("monthly_rent_10k", 0.0)),
            annual_interest_rate=float(body.get("annual_interest_rate", 4.0)),
            max_burden_pct=float(body.get("max_burden_pct", 30.0)),
        )
    except (ValueError, TypeError) as exc:
        return error_response(str(exc), 400)
    return ok_response(result)


@app.route("/api/correlation", methods=["POST", "GET"])
def api_correlation():
    logger.info("[REQUEST] %s /api/correlation", request.method)
    master = get_master_data()
    result = analysis.analyze_correlation(master)
    return ok_response(result)


@app.route("/api/sensitivity", methods=["POST"])
def api_sensitivity():
    body = request.get_json(silent=True) or {}
    base_weights = body.get("weights", analysis.PRESET_WEIGHTS["balanced"]["weights"])
    target_domain = str(body.get("target_domain", "housing"))
    logger.info("[REQUEST] POST /api/sensitivity target_domain=%s", target_domain)
    master = get_master_data()
    try:
        result = analysis.analyze_sensitivity(master, base_weights=base_weights, target_domain=target_domain)
    except ValueError as exc:
        return error_response(str(exc), 400)
    return ok_response(result)


@app.route("/api/download", methods=["GET"])
def api_download():
    logger.info("[REQUEST] GET /api/download")
    get_master_data()
    if not PROCESSED_CSV_PATH.exists():
        return error_response("전처리된 다운로드 파일이 존재하지 않습니다.", 404)
    return send_file(
        PROCESSED_CSV_PATH,
        mimetype="text/csv",
        as_attachment=True,
        download_name="my_family_assistant_17sido_2024.csv",
    )


@app.route("/api/data/reprocess", methods=["POST"])
def api_data_reprocess():
    global MASTER_CACHE
    logger.info("[REQUEST] POST /api/data/reprocess")
    try:
        MASTER_CACHE = data_processor.run_preprocessing()
    except OSError as exc:
        return error_response(f"서버리스 읽기 전용 환경에서는 파일 재저장이 불가합니다. 로컬에서 재처리 후 배포해 주세요. ({exc})", 400)
    return ok_response({
        "generated_at": MASTER_CACHE.get("generated_at"),
        "region_count": len(MASTER_CACHE.get("regions", [])),
        "raw_file_count": len(MASTER_CACHE.get("scan_info", {}).get("raw_files", [])),
    })


@app.route("/api/data/upload", methods=["POST"])
def api_data_upload():
    global MASTER_CACHE
    f = request.files.get("file")
    if not f or not f.filename:
        return error_response("업로드할 CSV 파일을 선택해 주세요.", 400)
    safe_name = os.path.basename(f.filename).strip()
    if not safe_name.lower().endswith(".csv"):
        return error_response("CSV 파일(.csv)만 업로드할 수 있습니다.", 400)
    try:
        data_processor.RAW_DIR.mkdir(parents=True, exist_ok=True)
        target_path = data_processor.RAW_DIR / safe_name
        f.save(target_path)
        logger.info("[UPLOAD] 새 원천 CSV 저장 및 재처리 시작: %s", safe_name)
        MASTER_CACHE = data_processor.run_preprocessing()
    except OSError as exc:
        return error_response(f"서버리스 읽기 전용 환경에서는 파일 업로드 저장이 불가합니다. 로컬에서 추가 후 배포해 주세요. ({exc})", 400)
    return ok_response({
        "filename": safe_name,
        "generated_at": MASTER_CACHE.get("generated_at"),
        "raw_file_count": len(MASTER_CACHE.get("scan_info", {}).get("raw_files", [])),
    })


@app.route("/api/chat", methods=["POST"])
def api_chat():
    body = request.get_json(silent=True) or {}
    question = str(body.get("question", "")).strip()
    logger.info("[REQUEST] POST /api/chat len=%d", len(question))
    master = get_master_data()
    result = chatbot.answer_data_question(master, question)
    return ok_response(result)


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "5000"))
    get_master_data()
    logger.info("[SERVER] My Family Assistant 서버 시작: http://%s:%d", host, port)
    app.run(host=host, port=port, debug=False)
