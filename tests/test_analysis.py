"""
My Family Assistant 단위 테스트 및 API 통합 테스트.
"""

import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import analysis
import app as flask_app
import data_processor


@pytest.fixture(scope="module")
def master_data():
    return data_processor.run_preprocessing()


@pytest.fixture(scope="module")
def client():
    flask_app.app.config["TESTING"] = True
    with flask_app.app.test_client() as c:
        yield c


def test_preprocess_17_regions(master_data):
    assert len(master_data["regions"]) == 17
    assert master_data["base_year"] == "2024"
    assert (data_processor.PROCESSED_DIR / "regions_master.json").exists()
    assert (data_processor.PROCESSED_DIR / "processed_summary.csv").exists()
    assert data_processor.DATA_SOURCES_MD.exists()


def test_normalize_equal_min_max():
    # 최댓값 == 최솟값이면 중립 50.0 부여, 결측은 None 유지
    res = analysis.normalize_series([10.0, 10.0, None, 10.0], higher_is_better=True)
    assert res == [50.0, 50.0, None, 50.0]


def test_scenario_1_child_birth_family(master_data):
    weights = {"housing": 15, "economy": 10, "childcare": 25, "education": 25, "medical": 15, "living": 5, "safety": 5}
    res = analysis.recommend_regions(
        master_data, weights_raw=weights, housing_type="jeonse", max_budget_10k=30000
    )
    assert len(res["top5"]) == 5
    assert math.isclose(sum(res["normalized_weights"].values()), 1.0, rel_tol=1e-3)
    assert res["top5"][0]["total_score"] >= res["top5"][1]["total_score"]


def test_scenario_2_housing_saving_wolse(master_data):
    weights = {"housing": 40, "economy": 15, "childcare": 10, "education": 10, "medical": 10, "living": 10, "safety": 5}
    res = analysis.recommend_regions(
        master_data,
        weights_raw=weights,
        housing_type="wolse",
        monthly_income_10k=450,
        own_capital_10k=5000,
        max_budget_10k=15000,
        monthly_rent_10k=60,
    )
    bs = res["budget_summary"]
    assert bs["housing_type"] == "wolse"
    assert bs["estimated_monthly_cost_10k"] > 60
    assert bs["housing_burden_rate_pct"] is not None


def test_scenario_3_job_focus_family(master_data):
    weights = {"housing": 15, "economy": 40, "childcare": 10, "education": 10, "medical": 10, "living": 10, "safety": 5}
    res = analysis.recommend_regions(master_data, weights_raw=weights)
    assert len(res["top5"]) == 5


def test_scenario_4_weight_change_shifts_scores(master_data):
    r1 = analysis.recommend_regions(master_data, weights_raw={"housing": 70, "economy": 5, "childcare": 5, "education": 5, "medical": 5, "living": 5, "safety": 5})
    r2 = analysis.recommend_regions(master_data, weights_raw={"housing": 5, "economy": 70, "childcare": 5, "education": 5, "medical": 5, "living": 5, "safety": 5})
    scores1 = {x["region"]: x["total_score"] for x in r1["all_ranked"]}
    scores2 = {x["region"]: x["total_score"] for x in r2["all_ranked"]}
    assert scores1["서울특별시"] != scores2["서울특별시"]


def test_exception_all_zero_weights(master_data):
    with pytest.raises(ValueError, match="중요도가 0"):
        analysis.recommend_regions(master_data, weights_raw={"housing": 0, "economy": 0})


def test_exception_zero_income_and_zero_budget(master_data):
    res = analysis.recommend_regions(
        master_data,
        weights_raw={"housing": 50, "economy": 50},
        monthly_income_10k=0,
        max_budget_10k=0,
    )
    assert res["budget_summary"]["housing_burden_rate_pct"] is None
    assert res["budget_summary"]["income_warning"] is not None
    assert all(x["budget_match_pct"] == 0.0 and x["meets_budget"] is False for x in res["all_ranked"])


def test_exception_negative_budget(master_data):
    with pytest.raises(ValueError, match="0 이상"):
        analysis.recommend_regions(master_data, weights_raw={"housing": 100}, max_budget_10k=-1000)


def test_exception_compare_single_region(master_data):
    with pytest.raises(ValueError, match="최소 2개"):
        analysis.compare_regions(master_data, ["서울특별시"])


def test_flask_api_endpoints(client):
    assert client.get("/").status_code == 200
    assert client.get("/health").get_json()["data"]["region_count"] == 17
    assert client.get("/api/metadata").status_code == 200
    assert client.get("/api/filters").status_code == 200
    assert client.get("/api/regions").status_code == 200
    assert client.get("/api/map?year=2024").status_code == 200
    assert client.post("/api/migration", json={"year": "2024", "region": "전체"}).status_code == 200
    assert client.post("/api/region/compare", json={"regions": ["서울특별시", "경기도"]}).status_code == 200
    assert client.post("/api/region/compare", json={"regions": ["서울특별시"]}).status_code == 400
    assert client.post("/api/region/recommend", json={"weights": {"housing": 50, "economy": 50}}).status_code == 200
    assert client.post("/api/region/recommend", json={"weights": {"housing": 0}}).status_code == 400
    assert client.post("/api/housing/budget", json={"monthly_income_10k": 500, "max_budget_10k": 30000}).status_code == 200
    assert client.get("/api/correlation").status_code == 200
    assert client.post("/api/sensitivity", json={"target_domain": "housing"}).status_code == 200
    assert client.get("/api/download").status_code == 200


def test_chat_endpoint(client):
    r1 = client.post("/api/chat", json={"question": "서울과 경기도 비교해줘"})
    assert r1.status_code == 200
    ans1 = r1.get_json()["data"]["answer"]
    assert "서울특별시" in ans1 and "경기도" in ans1
    r2 = client.post("/api/chat", json={"question": "전세 3억으로 가능한 지역은?"})
    assert r2.status_code == 200
    assert "예산 충족 지역" in r2.get_json()["data"]["answer"]
    r3 = client.post("/api/chat", json={"question": "2025년 영유아 순유입 1위는?"})
    assert r3.status_code == 200
    assert "인천" in r3.get_json()["data"]["answer"]
