/**
 * My Family Assistant (우리 가족 정착도우미) - Frontend Controller
 */

const STATE = {
  metadata: null,
  filters: null,
  charts: {},
  maps: {
    migration: null,
    migLayer: null,
    recommend: null,
    recLayer: null,
  },
  compareSelected: ["서울특별시", "경기도", "세종특별자치시"],
  recPreferred: [],
  weights: {
    housing: 20,
    economy: 30,
    childcare: 10,
    education: 10,
    medical: 15,
    living: 5,
    safety: 10,
  },
};

const PALETTE = [
  "#16324f", "#4a7c59", "#2563eb", "#d97706", "#7c3aed", "#0d9488",
];

function fmt(val, digits = 0) {
  if (val === null || val === undefined || Number.isNaN(val)) return "데이터 없음(-)";
  return Number(val).toLocaleString("ko-KR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

async function apiGet(url) {
  const res = await fetch(url);
  const json = await res.json();
  if (!res.ok || !json.ok) throw new Error(json.error || `HTTP ${res.status}`);
  return json.data;
}

async function apiPost(url, payload) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const json = await res.json();
  if (!res.ok || !json.ok) throw new Error(json.error || `HTTP ${res.status}`);
  return json.data;
}

function destroyChart(id) {
  if (STATE.charts[id]) {
    STATE.charts[id].destroy();
    delete STATE.charts[id];
  }
}

/* ==================== INITIALIZATION ==================== */
document.addEventListener("DOMContentLoaded", async () => {
  console.log("[PAGE] My Family Assistant 초기화 시작");
  bindTabNavigation();

  try {
    const [health, meta, filters] = await Promise.all([
      apiGet("/health"),
      apiGet("/api/metadata"),
      apiGet("/api/filters"),
    ]);
    STATE.metadata = meta;
    STATE.filters = filters;

    console.log("[DATA] 메타데이터 로드 완료:", {
      regions: health.region_count,
      rawFiles: health.raw_file_count,
      baseYear: meta.base_year,
    });

    const pill = document.getElementById("dataStatusPill");
    pill.textContent = `로컬 데이터 ${health.raw_file_count}개 · ${health.region_count}개 시도 (${meta.base_year} 기준)`;

    initTab1Controls(filters);
    initTab2Controls(filters, meta);
    initTab3Controls(filters, meta);
    initTab4Controls(meta);
    initChatbot();

    await Promise.all([
      loadTab1Data(),
      loadCorrelationTable(),
      loadCatalogTable(),
      runCompare(),
      runRecommend(),
    ]);
    console.log("[PAGE] 초기 대시보드 렌더링 완료");
  } catch (err) {
    console.error("[ERROR] 초기화 실패:", err);
    document.getElementById("dataStatusPill").textContent = "데이터 로드 오류";
  }
});

function bindTabNavigation() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.dataset.tab;
      console.log("[TAB] 탭 전환:", targetId);
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(targetId).classList.add("active");

      // Leaflet 지도 크기 재계산
      setTimeout(() => {
        if (targetId === "tab-migration" && STATE.maps.migration) {
          STATE.maps.migration.invalidateSize();
        }
        if (targetId === "tab-recommend" && STATE.maps.recommend) {
          STATE.maps.recommend.invalidateSize();
        }
      }, 150);
    });
  });
}

/* ==================== TAB 1: 청년 인구이동 현황 ==================== */
function initTab1Controls(filters) {
  const yrSel = document.getElementById("migYearSelect");
  filters.years.forEach((y) => {
    const opt = document.createElement("option");
    opt.value = y;
    opt.textContent = `${y}년`;
    if (y === filters.default_year) opt.selected = true;
    yrSel.appendChild(opt);
  });

  const regSel = document.getElementById("migRegionSelect");
  const allOpt = document.createElement("option");
  allOpt.value = "전체";
  allOpt.textContent = "전국 (전체 합계)";
  regSel.appendChild(allOpt);
  filters.regions.forEach((r) => {
    const opt = document.createElement("option");
    opt.value = r;
    opt.textContent = r;
    regSel.appendChild(opt);
  });

  yrSel.addEventListener("change", () => {
    console.log("[FILTER] 탭1 연도 변경:", yrSel.value);
    loadTab1Data();
  });
  regSel.addEventListener("change", () => {
    console.log("[FILTER] 탭1 지역 변경:", regSel.value);
    loadTab1Data();
  });
  const genderSel = document.getElementById("migGenderSelect");
  if (genderSel) {
    genderSel.addEventListener("change", () => {
      console.log("[FILTER] 탭1 성별 변경:", genderSel.value);
      loadTab1Data();
    });
  }
  const ageSel = document.getElementById("migAgeGroupSelect");
  if (ageSel) {
    ageSel.addEventListener("change", () => {
      console.log("[FILTER] 탭1 연령대 변경:", ageSel.value);
      loadTab1Data();
    });
  }
}

async function loadTab1Data() {
  const year = document.getElementById("migYearSelect").value || "2025";
  const region = document.getElementById("migRegionSelect").value || "전체";
  const gender = document.getElementById("migGenderSelect")?.value || "all";
  const ageGroup = document.getElementById("migAgeGroupSelect")?.value || "all";

  try {
    const [migData, mapData] = await Promise.all([
      apiPost("/api/migration", { year, region, gender, age_group: ageGroup }),
      apiGet(`/api/map?year=${encodeURIComponent(year)}&age_group=${encodeURIComponent(ageGroup)}`),
    ]);
    console.log("[MIGRATION] 인구이동 분석 응답 수신:", { year, region, ageGroup, rows: migData.cross_section.length });

    document.querySelectorAll(".yr-label").forEach((el) => (el.textContent = year));
    const ageLabel =
      ageGroup === "all" ? "전체 연령" : ageGroup === "infant" ? "영유아(0~4세)" : "청년(19~34세)";
    document.querySelectorAll(".age-label").forEach((el) => (el.textContent = ageLabel));
    document.getElementById("tsRegionLabel").textContent = migData.region_filter;

    const nat = migData.national_summary || {};
    document.getElementById("kpiNatYouthPop").textContent = nat.youth_pop != null ? `${fmt(nat.youth_pop)}명` : "데이터 없음(-)";
    const yShareNat = nat.total_pop && nat.youth_pop ? ((nat.youth_pop / nat.total_pop) * 100).toFixed(1) : null;
    document.getElementById("kpiNatYouthSub").textContent = yShareNat ? `전체 인구의 ${yShareNat}%` : "주민등록 기준";
    document.getElementById("kpiNatInfantPop").textContent = nat.infant_pop != null ? `${fmt(nat.infant_pop)}명` : "데이터 없음(-)";
    document.getElementById("kpiNatTotalPop").textContent = nat.total_pop != null ? `${fmt(nat.total_pop)}명` : "데이터 없음(-)";
    const nwVal = nat.newlywed_couples != null ? nat.newlywed_couples : nat.latest_newlywed_couples;
    const nwYr = nat.newlywed_year || year;
    document.getElementById("kpiNatNewlywedYr").textContent = nwYr;
    document.getElementById("kpiNatNewlywed").textContent = nwVal != null ? `${fmt(nwVal)}쌍` : "데이터 없음(-)";
    document.getElementById("kpiNatNewlywedSub").textContent =
      nat.newlywed_couples != null ? "혼인 7년 이내 (단위: 쌍)" : `${year}년 미공표 · ${nwYr}년 최신 공표 기준`;

    const totalInflow = migData.cross_section.reduce((acc, r) => acc + (r.inflow || 0), 0);
    document.getElementById("kpiInflow").textContent = `${fmt(totalInflow)}명`;

    if (migData.top_inflow.length) {
      const top = migData.top_inflow[0];
      document.getElementById("kpiTopInflow").textContent = top.short_name;
      document.getElementById("kpiTopInflowSub").textContent = `순이동 +${fmt(top.net_migration)}명 (순이동률 ${fmt(top.net_migration_rate, 2)}%)`;
    }
    if (migData.top_outflow.length) {
      const low = migData.top_outflow[0];
      document.getElementById("kpiTopOutflow").textContent = low.short_name;
      document.getElementById("kpiTopOutflowSub").textContent = `순이동 ${fmt(low.net_migration)}명 (순이동률 ${fmt(low.net_migration_rate, 2)}%)`;
    }

    const ysStats = migData.summary_stats?.youth_share_pct;
    document.getElementById("kpiYouthShare").textContent = ysStats?.mean !== null ? `${fmt(ysStats.mean, 2)}%` : "데이터 없음(-)";
    document.getElementById("kpiYouthShareSub").textContent = `중앙값 ${fmt(ysStats?.median, 2)}% (범위 ${fmt(ysStats?.min, 1)}~${fmt(ysStats?.max, 1)}%)`;

    renderMigrationMap(mapData);
    renderMigrationTimeseries(migData.timeseries);
    renderInOutFlowBar(migData.cross_section);
    renderNetCountRankBar(migData.cross_section);
    renderNetRateBar(migData.cross_section);
  } catch (err) {
    console.error("[ERROR] 탭1 데이터 로드 실패:", err);
  }
}

function renderMigrationMap(mapData) {
  const container = document.getElementById("migrationMap");
  if (!STATE.maps.migration) {
    STATE.maps.migration = L.map(container).setView([36.3, 127.8], 7);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      maxZoom: 18,
    }).addTo(STATE.maps.migration);
    STATE.maps.migLayer = L.layerGroup().addTo(STATE.maps.migration);
  }

  const layer = STATE.maps.migLayer;
  layer.clearLayers();

  const notice = document.getElementById("mapGeoNotice");
  notice.textContent = mapData.has_geojson
    ? "GeoJSON 행정구역 경계 기반"
    : "data/geo/ GeoJSON 미제공 -> 17개 시도 중심 좌표 마커 (클릭 시 상세 통계)";

  mapData.points.forEach((pt) => {
    const net = pt.net_migration;
    const isPos = net !== null && net >= 0;
    const color = net === null ? "#94a3b8" : isPos ? "#2e7d32" : "#c94a4a";
    const radius = net === null ? 8 : Math.min(24, Math.max(8, Math.sqrt(Math.abs(net)) * 0.08 + 7));

    const marker = L.circleMarker([pt.lat, pt.lng], {
      radius,
      color,
      fillColor: color,
      fillOpacity: 0.65,
      weight: 2,
    }).addTo(layer);

    const scopeTxt =
      pt.age_group === "all" ? "전체 연령" : pt.age_group === "infant" ? "영유아(0~4세)" : "청년(19~34세)";
    marker.bindPopup(`
      <strong>${pt.region} (${pt.year}년 · ${scopeTxt})</strong><br/>
      총전입: ${fmt(pt.inflow)}명 · 총전출: ${fmt(pt.outflow)}명<br/>
      순이동: <b>${net !== null && net > 0 ? "순유입 +" : "순유출 "}${fmt(net)}명</b> (${fmt(pt.net_migration_rate, 2)}%)<br/>
      청년(19~34세) 비중: ${fmt(pt.youth_share_pct, 2)}%<br/>
      영유아(0~5세) 인구: ${fmt(pt.infant_pop)}명
    `);
  });
  console.log("[MAP] 인구이동 지도 렌더링 완료:", mapData.points.length);
}

function renderMigrationTimeseries(series) {
  destroyChart("migTs");
  const filtered = series.filter((s) => s.year !== "2016" && s.year !== "2026.10");
  const ctx = document.getElementById("migTimeseriesChart");
  STATE.charts.migTs = new Chart(ctx, {
    type: "line",
    data: {
      labels: filtered.map((s) => `${s.year}년`),
      datasets: [
        {
          label: "청년(19~34세) 인구 (만 명)",
          data: filtered.map((s) => (s.youth_pop != null ? Number((s.youth_pop / 10000).toFixed(1)) : null)),
          borderColor: "#2563eb",
          backgroundColor: "rgba(37,99,235,0.1)",
          tension: 0.25,
          yAxisID: "y",
        },
        {
          label: "영유아(0~5세) 인구 (만 명)",
          data: filtered.map((s) => (s.infant_pop != null ? Number((s.infant_pop / 10000).toFixed(1)) : null)),
          borderColor: "#4a7c59",
          backgroundColor: "rgba(74,124,89,0.1)",
          tension: 0.25,
          yAxisID: "y1",
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        y: { position: "left", title: { display: true, text: "청년 인구 (만 명)" } },
        y1: { position: "right", grid: { drawOnChartArea: false }, title: { display: true, text: "영유아 인구 (만 명)" } },
      },
    },
  });
  console.log("[CHART] 연도별 청년·영유아 인구 시계열 차트 렌더링");
}

function renderInOutFlowBar(crossSection) {
  destroyChart("inOutFlow");
  const sorted = [...crossSection]
    .filter((r) => r.inflow !== null || r.outflow !== null)
    .sort((a, b) => (b.inflow || 0) - (a.inflow || 0));

  const ctx = document.getElementById("migInOutFlowChart");
  if (!ctx) return;
  STATE.charts.inOutFlow = new Chart(ctx, {
    type: "bar",
    data: {
      labels: sorted.map((r, idx) => `${idx + 1}위 ${r.short_name}`),
      datasets: [
        {
          label: "총유입 (전입, 명)",
          data: sorted.map((r) => r.inflow),
          backgroundColor: "#2563eb",
          borderRadius: 4,
        },
        {
          label: "총유출 (전출, 명)",
          data: sorted.map((r) => r.outflow),
          backgroundColor: "#f59e0b",
          borderRadius: 4,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: "top" } },
      scales: {
        y: {
          ticks: {
            callback: (v) => Number(v).toLocaleString("ko-KR"),
          },
        },
      },
    },
  });
}

function renderNetCountRankBar(crossSection) {
  destroyChart("netCountRank");
  const sorted = [...crossSection]
    .filter((r) => r.net_migration !== null)
    .sort((a, b) => b.net_migration - a.net_migration);

  const ctx = document.getElementById("migNetCountChart");
  if (!ctx) return;
  STATE.charts.netCountRank = new Chart(ctx, {
    type: "bar",
    data: {
      labels: sorted.map((r, idx) => `${idx + 1}위 ${r.short_name} (${r.net_migration >= 0 ? "순유입" : "순유출"})`),
      datasets: [
        {
          label: "순유입 (+명, 인구 증가)",
          data: sorted.map((r) => (r.net_migration >= 0 ? r.net_migration : null)),
          backgroundColor: "#4a7c59",
          borderRadius: 4,
          grouped: false,
        },
        {
          label: "순유출 (-명, 인구 감소)",
          data: sorted.map((r) => (r.net_migration < 0 ? r.net_migration : null)),
          backgroundColor: "#c94a4a",
          borderRadius: 4,
          grouped: false,
        },
      ],
    },
    options: {
      indexAxis: "y",
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: true, position: "top" },
        tooltip: {
          callbacks: {
            label: (c) => {
              const v = Number(c.raw || 0);
              return ` ${v >= 0 ? "순유입 +" : "순유출 "}${v.toLocaleString("ko-KR")}명`;
            },
          },
        },
      },
      scales: {
        x: {
          ticks: {
            callback: (v) => Number(v).toLocaleString("ko-KR"),
          },
        },
        y: {
          ticks: {
            autoSkip: false,
            font: { size: 11 },
          },
        },
      },
    },
  });
}

function renderNetRateBar(crossSection) {
  destroyChart("netRate");
  const sorted = [...crossSection]
    .filter((r) => r.net_migration_rate !== null)
    .sort((a, b) => b.net_migration_rate - a.net_migration_rate);

  const ctx = document.getElementById("migNetRateChart");
  STATE.charts.netRate = new Chart(ctx, {
    type: "bar",
    data: {
      labels: sorted.map((r, idx) => `${idx + 1}위 ${r.short_name}`),
      datasets: [{
        label: "순이동률 (%)",
        data: sorted.map((r) => r.net_migration_rate),
        backgroundColor: sorted.map((r) => (r.net_migration_rate >= 0 ? "#4a7c59" : "#c94a4a")),
        borderRadius: 4,
      }],
    },
    options: {
      indexAxis: "y",
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        y: {
          ticks: {
            autoSkip: false,
            font: { size: 11 },
          },
        },
      },
    },
  });
  console.log("[CHART] 순이동률 막대 차트 렌더링");
}

function renderNewlywedBirthChart(records) {
  destroyChart("nwBirth");
  if (!records || !records.length) return;
  const years = records[0].series.map((s) => s.year);
  const selectedBrackets = records.filter((r) =>
    ["합계", "3,000~5,000만원미만", "5,000~7,000만원미만", "7,000~10,000만원미만", "1억원 이상"].includes(r.income_bracket)
  );
  const ctx = document.getElementById("newlywedBirthChart");
  STATE.charts.nwBirth = new Chart(ctx, {
    type: "line",
    data: {
      labels: years,
      datasets: selectedBrackets.map((b, i) => ({
        label: b.income_bracket,
        data: b.series.map((s) => s.avg_births),
        borderColor: PALETTE[i % PALETTE.length],
        tension: 0.25,
      })),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: { y: { title: { display: true, text: "평균 출생아 수 (명)" } } },
    },
  });
}

async function loadCorrelationTable() {
  try {
    const corr = await apiGet("/api/correlation");
    const tbody = document.querySelector("#correlationTable tbody");
    tbody.innerHTML = "";
    corr.correlations.forEach((row) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${row.target_label}</td>
        <td>${row.feature_label}</td>
        <td>${row.n}</td>
        <td><b>${row.pearson_r}</b></td>
        <td>${row.pearson_p}</td>
        <td><b>${row.spearman_rho}</b></td>
        <td>${row.spearman_p}</td>
      `;
      tbody.appendChild(tr);
    });
  } catch (err) {
    console.error("[ERROR] 상관관계 로드 실패:", err);
  }
}

/* ==================== TAB 2: 지역별 정주 환경 비교 ==================== */
function initTab2Controls(filters, meta) {
  const chipBox = document.getElementById("compareRegionChips");
  filters.regions.forEach((r) => {
    const chip = document.createElement("span");
    chip.className = "region-chip" + (STATE.compareSelected.includes(r) ? " selected" : "");
    chip.textContent = r;
    chip.addEventListener("click", () => {
      if (STATE.compareSelected.includes(r)) {
        STATE.compareSelected = STATE.compareSelected.filter((x) => x !== r);
        chip.classList.remove("selected");
      } else {
        if (STATE.compareSelected.length >= 5) {
          showBoxError("compareErrorBox", "최대 5개 지역까지 선택할 수 있습니다.");
          return;
        }
        STATE.compareSelected.push(r);
        chip.classList.add("selected");
      }
      hideBoxError("compareErrorBox");
      console.log("[COMPARE] 비교 지역 선택 변경:", STATE.compareSelected);
    });
    chipBox.appendChild(chip);
  });

  const searchInput = document.getElementById("compareSearchInput");
  if (searchInput) {
    searchInput.addEventListener("input", () => {
      const q = searchInput.value.trim();
      chipBox.querySelectorAll(".region-chip").forEach((c) => {
        c.style.display = !q || c.textContent.includes(q) ? "" : "none";
      });
    });
  }
  renderScoringBasis(meta);

  const statusRow = document.getElementById("domainStatusRow");
  Object.values(meta.domain_availability).forEach((d) => {
    const badge = document.createElement("span");
    badge.className = "domain-badge" + (d.available ? "" : " disabled");
    badge.textContent = d.available ? `${d.label}: 활성` : `${d.label}: 데이터 미제공`;
    badge.title = d.note;
    statusRow.appendChild(badge);
  });

  document.getElementById("runCompareBtn").addEventListener("click", runCompare);
  const cmpViewSel = document.getElementById("compareMetricView");
  if (cmpViewSel) {
    cmpViewSel.addEventListener("change", () => {
      if (STATE.lastCompareData) renderCompareBar(STATE.lastCompareData);
    });
  }
}

async function runCompare() {
  hideBoxError("compareErrorBox");
  try {
    const data = await apiPost("/api/region/compare", { regions: STATE.compareSelected });
    STATE.lastCompareData = data;
    console.log("[COMPARE] 정주 환경 비교 완료:", data.items.map((x) => x.region));
    renderCompareRadar(data);
    renderCompareScoreSummary(data);
    renderCompareBar(data);
    renderCompareTable(data);
    renderCompareSummaryCards(data);
  } catch (err) {
    console.error("[ERROR] 지역 비교 오류:", err);
    showBoxError("compareErrorBox", err.message);
  }
}

function renderCompareRadar(data) {
  destroyChart("cmpRadar");
  const domainKeys = Object.keys(data.domain_labels);
  const ctx = document.getElementById("compareRadarChart");
  STATE.charts.cmpRadar = new Chart(ctx, {
    type: "radar",
    data: {
      labels: domainKeys.map((k) => data.domain_labels[k]),
      datasets: data.items.map((it, i) => ({
        label: it.short_name,
        data: domainKeys.map((k) => it.domain_scores[k] ?? 0),
        borderColor: PALETTE[i % PALETTE.length],
        backgroundColor: PALETTE[i % PALETTE.length] + "22",
      })),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: { r: { min: 0, max: 100 } },
    },
  });
}

function renderCompareScoreSummary(data) {
  const box = document.getElementById("compareScoreSummary");
  if (!box || !data?.items?.length) return;
  const labels = data.domain_labels || {};
  const lines = data.items.map((it) => {
    const entries = Object.entries(it.domain_scores || {}).filter(([, v]) => v !== null && v !== undefined);
    entries.sort((a, b) => b[1] - a[1]);
    if (!entries.length) return "";
    const [hiK, hiV] = entries[0];
    const [loK, loV] = entries[entries.length - 1];
    return `<div><b>${it.region}</b> — <span style="color:#15803d;">▲ 최고: ${labels[hiK] || hiK} ${fmt(hiV, 2)}점</span> · <span style="color:#b91c1c;">▼ 최저: ${labels[loK] || loK} ${fmt(loV, 2)}점</span></div>`;
  });
  box.innerHTML = `
    <div style="margin-top:12px;padding:10px 12px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;font-size:12.5px;line-height:1.6;">
      <div style="margin-bottom:4px;"><b>📌 점수 산출 요약:</b> 전국 17개 시도 평균=50점 기준 <code>T = 50 + 12×Z</code> (15~90점)</div>
      ${lines.join("")}
    </div>
  `;
}

function renderCompareBar(data) {
  destroyChart("cmpBar");
  const view = document.getElementById("compareMetricView")?.value || "housing_reality";
  const titleEl = document.getElementById("compareBarTitle");
  const ctx = document.getElementById("compareBarChart");

  if (view === "t_scores") {
    if (titleEl) titleEl.textContent = "지역별 7개 정주 분야 T-점수 비교";
    const domainKeys = ["housing", "economy", "childcare", "education", "medical", "living", "safety"];
    STATE.charts.cmpBar = new Chart(ctx, {
      type: "bar",
      data: {
        labels: domainKeys.map((k) => data.domain_labels[k]),
        datasets: data.items.map((it, i) => ({
          label: it.short_name,
          data: domainKeys.map((k) => it.domain_scores[k]),
          backgroundColor: PALETTE[i % PALETTE.length],
          borderRadius: 4,
        })),
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: { y: { min: 0, max: 100, title: { display: true, text: "T-점수 (평균 50 · 15~90점)" } } },
      },
    });
    return;
  }

  let specs = [];
  let yLabel = "";
  if (view === "housing_reality") {
    if (titleEl) titleEl.textContent = "지역별 주거비 현실 비교 (연소득 vs 전세가)";
    yLabel = "금액 (만원)";
    specs = [
      ["신혼부부 연소득 중앙값", (r) => r.income_median_10k],
      ["주택종합 평균 전세가", (r) => r.avg_jeonse_10k],
      ["아파트 평균 전세가", (r) => r.apt_jeonse_10k],
    ];
  } else if (view === "childcare_edu") {
    if (titleEl) titleEl.textContent = "보육·교육 접근성 비교 (생활권 밀집도 · 학급)";
    yLabel = "수치 (개 / 명)";
    specs = [
      ["10㎢당 어린이집(개)", (r) => r.daycare_per_10km2],
      ["10㎢당 유치원·초등(개)", (r) => r.schools_per_10km2],
      ["초등 학급당 학생 수(명)", (r) => r.students_per_class_elem],
      ["천명당 사설학원(개)", (r) => r.academy_per_1k],
    ];
  } else {
    if (titleEl) titleEl.textContent = "의료·생활·안전 핵심지표 비교";
    yLabel = "수치";
    specs = [
      ["천명당 의사 수(명)", (r) => r.doctors_per_1k],
      ["10만명당 소아·산부인과(개)", (r) => r.pediatric_obgyn_per_100k],
      ["천명당 도시공원(㎡)", (r) => r.park_area_per_1k],
      ["1만명당 교통사고(건)", (r) => r.traffic_accidents_per_10k],
    ];
  }

  STATE.charts.cmpBar = new Chart(ctx, {
    type: "bar",
    data: {
      labels: specs.map(([lbl]) => lbl),
      datasets: data.items.map((it, i) => ({
        label: it.short_name,
        data: specs.map(([, fn]) => fn(it.raw)),
        backgroundColor: PALETTE[i % PALETTE.length],
        borderRadius: 4,
      })),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        y: {
          title: { display: true, text: yLabel },
          ticks: { callback: (v) => Number(v).toLocaleString("ko-KR") },
        },
      },
    },
  });
}

function renderCompareTable(data) {
  const thead = document.querySelector("#compareTable thead");
  const tbody = document.querySelector("#compareTable tbody");
  thead.innerHTML = `<tr><th>지표 (2024년 기준)</th>${data.items.map((i) => `<th>${i.region}</th>`).join("")}</tr>`;

  const rows = [
    ["__GROUP__", "💰 경제 · 소득 여건"],
    ["신혼부부 소득 중앙값 (만원)", (r) => fmt(r.income_median_10k)],
    ["신혼부부 소득 평균 (만원)", (r) => fmt(r.income_mean_10k)],
    ["신혼부부 맞벌이 비율 (%)", (r) => fmt(r.dual_income_rate, 1)],
    ["1인당 GRDP (만원)", (r) => fmt(r.grdp_per_capita_10k)],
    ["__GROUP__", "🏠 주거 · 실제 주택시세"],
    ["소득 대비 전세가 배수 (년 · 전세÷연소득)", (r) => (r.avg_jeonse_10k && r.income_median_10k ? fmt(r.avg_jeonse_10k / r.income_median_10k, 2) + "년" : "데이터 없음(-)")],
    ["신혼부부 주택 소유율 (%)", (r) => fmt(r.homeownership_rate, 1)],
    ["3억원 이하 주택자산 비율 (%)", (r) => fmt(r.asset_under_300m_pct, 1)],
    ["주택종합 평균 매매가 (만원)", (r) => fmt(r.avg_sale_10k)],
    ["주택종합 평균 전세가 (만원)", (r) => fmt(r.avg_jeonse_10k)],
    ["주택종합 평균 월세 (만원)", (r) => fmt(r.avg_wolse_10k, 1)],
    ["아파트 평균 매매가 (만원)", (r) => fmt(r.apt_sale_10k)],
    ["아파트 평균 전세가 (만원)", (r) => fmt(r.apt_jeonse_10k)],
    ["30년 이상 노후주택 비율 (%)", (r) => fmt(r.aging_housing_pct, 1)],
    ["인구 1만명당 공공임대 공급 (호)", (r) => fmt(r.public_rental_per_10k, 1)],
    ["__GROUP__", "👶 육아 · 교육 환경"],
    ["영유아 천명당 어린이집 수 (개)", (r) => fmt(r.daycare_per_1k_infants, 2)],
    ["생활권 10㎢당 어린이집 수 (개)", (r) => fmt(r.daycare_per_10km2, 2)],
    ["초등학교 학급당 학생 수 (명)", (r) => fmt(r.students_per_class_elem, 2)],
    ["초등학교 교원 1인당 학생 수 (명)", (r) => fmt(r.students_per_teacher_elem, 2)],
    ["인구 천명당 사설학원 수 (개)", (r) => fmt(r.academy_per_1k, 1)],
    ["생활권 10㎢당 유치원·초등 (개)", (r) => fmt(r.schools_per_10km2, 2)],
    ["__GROUP__", "🏥 의료 · 생활 · 안전"],
    ["인구 천명당 의사 수 (명)", (r) => fmt(r.doctors_per_1k, 2)],
    ["인구 10만명당 소아·산부인과 의원 (개)", (r) => fmt(r.pediatric_obgyn_per_100k, 2)],
    ["인구 천명당 도시공원 면적 (㎡)", (r) => fmt(r.park_area_per_1k, 2)],
    ["인구 천명당 도서관 열람석 수 (석)", (r) => fmt(r.library_seats_per_1k, 2)],
    ["인구 십만명당 문화기반시설 (개)", (r) => fmt(r.culture_facilities_per_100k, 1)],
    ["인구 1만명당 교통사고 건수 (건)", (r) => fmt(r.traffic_accidents_per_10k, 2)],
    ["아동 1만명당 어린이 교통사고 (건)", (r) => fmt(r.child_traffic_accidents_per_10k_children, 2)],
    ["__GROUP__", "📌 [참고] 최신 시세(2026.10) · 최신 인구(2025) — 점수 산출 제외"],
    ["[최신 2026.10] 주택종합 평균 매매가 (만원)", (r) => fmt(r.latest_sale_10k)],
    ["[최신 2026.10] 주택종합 평균 전세가 (만원)", (r) => fmt(r.latest_jeonse_10k)],
    ["[최신 2026.10] 주택종합 평균 월세 (만원)", (r) => fmt(r.latest_wolse_10k, 1)],
    ["[최신 2025] 주민등록 총인구 (명)", (r) => fmt(r.population_2025)],
    ["[최신 2025] 청년(19~34세) 인구 (명)", (r) => fmt(r.youth_pop_2025)],
  ];

  const colSpan = data.items.length + 1;
  tbody.innerHTML = rows
    .map(([label, fn]) => {
      if (label === "__GROUP__") {
        return `<tr style="background:#f1f5f9;"><td colspan="${colSpan}" style="font-weight:700;color:#0f172a;">${fn}</td></tr>`;
      }
      return `<tr><td>${label}</td>${data.items.map((i) => `<td>${fn(i.raw)}</td>`).join("")}</tr>`;
    })
    .join("");
}

function renderCompareSummaryCards(data) {
  const wrap = document.getElementById("compareSummaryCards");
  wrap.innerHTML = data.items
    .map(
      (it) => `
      <div class="card summary-card">
        <h4>${it.region}</h4>
        <div class="tag-good">강점</div>
        <ul>${it.strengths.map((s) => `<li>${s}</li>`).join("")}</ul>
        <div class="tag-weak">보완 필요</div>
        <ul>${it.weaknesses.map((w) => `<li>${w}</li>`).join("")}</ul>
      </div>
    `
    )
    .join("");
}

let _CATALOG_CACHE = [];
async function loadCatalogTable() {
  try {
    const res = await apiGet("/api/catalog");
    _CATALOG_CACHE = res.datasets || [];
    const sel = document.getElementById("catalogDomainFilter");
    if (sel) {
      const domains = [...new Set(_CATALOG_CACHE.map((d) => d.domain))];
      domains.forEach((dm) => {
        const opt = document.createElement("option");
        opt.value = dm;
        opt.textContent = dm;
        sel.appendChild(opt);
      });
      sel.addEventListener("change", () => renderCatalogRows(sel.value));
    }
    renderCatalogRows("전체");
  } catch (err) {
    console.error("[ERROR] 추천 데이터셋 카탈로그 로드 실패:", err);
  }
}

function renderCatalogRows(domainFilter) {
  const tbody = document.querySelector("#catalogTable tbody");
  if (!tbody) return;
  const rows = domainFilter === "전체"
    ? _CATALOG_CACHE
    : _CATALOG_CACHE.filter((d) => d.domain === domainFilter);
  tbody.innerHTML = rows
    .map(
      (d) => `
      <tr>
        <td><b>${d.domain}</b></td>
        <td>${d.title}</td>
        <td>${d.org_nm || "-"}</td>
        <td>${d.list_type || "-"}</td>
        <td>${d.updated_at || "-"}</td>
        <td>${d.page_url ? `<a href="${d.page_url}" target="_blank" rel="noopener">바로가기</a>` : "-"}</td>
      </tr>
    `
    )
    .join("");
}

/* ==================== TAB 3: 맞춤형 지역 추천 ==================== */
function initTab3Controls(filters, meta) {
  // 프리셋 드롭다운
  const presetSel = document.getElementById("recPresetSelect");
  Object.entries(meta.presets).forEach(([k, p]) => {
    const opt = document.createElement("option");
    opt.value = k;
    opt.textContent = p.label;
    presetSel.appendChild(opt);
  });
  const customOpt = document.createElement("option");
  customOpt.value = "custom";
  customOpt.textContent = "직접 설정";
  presetSel.appendChild(customOpt);

  // 가중치 슬라이더 생성
  const sliderBox = document.getElementById("weightSliders");
  Object.entries(meta.domain_labels).forEach(([dk, label]) => {
    const val = STATE.weights[dk] ?? 0;
    const row = document.createElement("div");
    row.className = "slider-row";
    row.innerHTML = `
      <div class="slider-top">
        <span>${label}</span>
        <b id="wVal_${dk}">${val}%</b>
      </div>
      <input type="range" id="wRange_${dk}" min="0" max="100" step="5" value="${val}" />
    `;
    sliderBox.appendChild(row);

    const rangeEl = row.querySelector("input");
    rangeEl.addEventListener("input", () => {
      STATE.weights[dk] = Number(rangeEl.value);
      document.getElementById(`wVal_${dk}`).textContent = `${rangeEl.value}%`;
      presetSel.value = "custom";
      updateWeightSumBadge();
    });
    rangeEl.addEventListener("change", () => {
      console.log("[WEIGHT] 슬라이더 변경:", dk, STATE.weights[dk]);
      runRecommend();
    });
  });

  presetSel.addEventListener("change", () => {
    const key = presetSel.value;
    if (key !== "custom" && meta.presets[key]) {
      const pw = meta.presets[key].weights;
      Object.entries(pw).forEach(([dk, v]) => {
        STATE.weights[dk] = v;
        const rEl = document.getElementById(`wRange_${dk}`);
        if (rEl) rEl.value = v;
        const vEl = document.getElementById(`wVal_${dk}`);
        if (vEl) vEl.textContent = `${v}%`;
      });
      updateWeightSumBadge();
      console.log("[WEIGHT] 프리셋 적용:", key, STATE.weights);
      runRecommend();
    }
  });

  // 희망 지역 칩
  const prefBox = document.getElementById("recPreferredChips");
  filters.regions.forEach((r) => {
    const chip = document.createElement("span");
    chip.className = "region-chip";
    chip.textContent = STATE.metadata ? r.replace("특별시", "").replace("광역시", "").replace("특별자치시", "").replace("특별자치도", "") : r;
    chip.title = r;
    chip.addEventListener("click", () => {
      if (STATE.recPreferred.includes(r)) {
        STATE.recPreferred = STATE.recPreferred.filter((x) => x !== r);
        chip.classList.remove("selected");
      } else {
        STATE.recPreferred.push(r);
        chip.classList.add("selected");
      }
      runRecommend();
    });
    prefBox.appendChild(chip);
  });

  // 민감도 분석 대상 분야 드롭다운
  const sensSel = document.getElementById("sensitivityDomainSelect");
  Object.entries(meta.domain_labels).forEach(([dk, label]) => {
    const opt = document.createElement("option");
    opt.value = dk;
    opt.textContent = `${label} 가중치 변화`;
    sensSel.appendChild(opt);
  });
  sensSel.addEventListener("change", loadSensitivity);

  document.getElementById("runRecommendBtn").addEventListener("click", runRecommend);
  const scopeSel = document.getElementById("recRegionScope");
  if (scopeSel) scopeSel.addEventListener("change", runRecommend);
  const childAgeSel = document.getElementById("recChildAge");
  if (childAgeSel) {
    childAgeSel.addEventListener("change", () => {
      const v = childAgeSel.value;
      const targetPreset = (v === "infant" || v === "elementary") ? "child_birth" : "balanced";
      if (meta.presets[targetPreset]) {
        presetSel.value = targetPreset;
        presetSel.dispatchEvent(new Event("change"));
      }
    });
  }
  updateWeightSumBadge();
}

function updateWeightSumBadge() {
  const sum = Object.values(STATE.weights).reduce((a, b) => a + b, 0);
  const badge = document.getElementById("weightSumBadge");
  badge.textContent = `원시 합계: ${sum}% -> 100% 자동 정규화`;
}

async function runRecommend() {
  hideBoxError("recErrorBox");
  const payload = {
    monthly_income_10k: Number(document.getElementById("recIncome").value),
    own_capital_10k: Number(document.getElementById("recCapital").value),
    housing_type: document.getElementById("recHousingType").value,
    max_budget_10k: Number(document.getElementById("recMaxBudget").value),
    monthly_rent_10k: Number(document.getElementById("recMonthlyRent").value),
    annual_interest_rate: Number(document.getElementById("recInterestRate").value),
    max_burden_pct: Number(document.getElementById("recMaxBurden").value),
    region_scope: document.getElementById("recRegionScope")?.value || "all",
    preferred_regions: STATE.recPreferred,
    weights: STATE.weights,
  };

  try {
    const data = await apiPost("/api/region/recommend", payload);
    console.log("[RECOMMEND] 추천 결과 수신:", data.top5.map((x) => `${x.rank}.${x.short_name}(${x.total_score})`));
    renderBudgetSummary(data.budget_summary);
    renderTop5Cards(data.top5);
    renderRecStackedChart(data.top5);
    renderRecRadarChart(data.top5.slice(0, 3));
    renderRecommendMap(data.top5);
    await loadSensitivity();
  } catch (err) {
    console.error("[ERROR] 추천 계산 실패:", err);
    showBoxError("recErrorBox", err.message);
  }
}

function renderBudgetSummary(b) {
  document.getElementById("simLoan").textContent = `${fmt(b.needed_loan_10k)}만원`;
  document.getElementById("simInterest").textContent = `${fmt(b.monthly_interest_10k, 1)}만원`;
  document.getElementById("simMonthlyCost").textContent = `${fmt(b.estimated_monthly_cost_10k, 1)}만원`;
  document.getElementById("simBurden").textContent = b.housing_burden_rate_pct !== null ? `${fmt(b.housing_burden_rate_pct, 1)}%` : "계산 불가";
  document.getElementById("budgetNote").textContent = b.note;

  if (b.income_warning) {
    showBoxError("simIncomeWarning", b.income_warning);
  } else {
    hideBoxError("simIncomeWarning");
  }
}

function renderTop5Cards(top5) {
  const wrap = document.getElementById("top5Container");
  if (!top5.length) {
    wrap.innerHTML = `<div class="alert-box">조건에 해당하는 후보 지역이 없습니다.</div>`;
    return;
  }
  wrap.innerHTML = top5
    .map(
      (item) => `
      <div class="rank-card">
        <div class="rank-card-top">
          <div class="rank-title">
            <span class="rank-badge">${item.rank}위</span>${item.region}
          </div>
          <div>
            <span class="${item.meets_budget ? "budget-ok" : "budget-warn"}">
              ${item.meets_budget ? "예산 조건 충족" : "예산 한도초과"} (적합도 ${fmt(item.total_score, 1)}점)
            </span>
            <span class="score-pill">${fmt(item.total_score, 1)}점</span>
          </div>
        </div>
        ${
          !item.meets_budget && item.over_budget_reasons?.length
            ? `<div class="alert-box" style="margin:8px 0;padding:8px 12px;font-size:12.5px;"><b>한도초과 사유:</b> ${item.over_budget_reasons.join(" · ")}</div>`
            : ""
        }
        <div class="rank-metrics">
          <span>소득 중앙값: <b>${fmt(item.metrics.income_median_10k)}만원</b></span>
          <span>맞벌이 비율: <b>${fmt(item.metrics.dual_income_rate, 1)}%</b></span>
          <span>평균 전세가: <b>${fmt(item.metrics.avg_jeonse_10k)}만원</b></span>
          <span>주택소유율: <b>${fmt(item.metrics.homeownership_rate, 1)}%</b></span>
          <span>어린이집(천명당): <b>${fmt(item.metrics.daycare_per_1k_infants, 1)}개</b></span>
          <span>데이터 충족률: <b>${fmt(item.data_completeness_pct, 0)}%</b></span>
        </div>
        <div class="rank-reason">${item.reason}</div>
        <div class="rank-metrics">
          <span class="tag-good">강점: ${item.strengths.join(" / ")}</span>
          <span class="tag-weak">보완: ${item.weaknesses.join(" / ")}</span>
        </div>
      </div>
    `
    )
    .join("");
}

function renderRecStackedChart(top5) {
  destroyChart("recStacked");
  const domainKeys = Object.keys(STATE.metadata.domain_labels);
  const ctx = document.getElementById("recStackedChart");
  STATE.charts.recStacked = new Chart(ctx, {
    type: "bar",
    data: {
      labels: top5.map((x) => `${x.rank}위 ${x.short_name}`),
      datasets: domainKeys.map((dk, i) => ({
        label: STATE.metadata.domain_labels[dk],
        data: top5.map((x) => x.weighted_contributions[dk] ?? 0),
        backgroundColor: PALETTE[i % PALETTE.length],
      })),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        x: { stacked: true },
        y: { stacked: true, max: 100, title: { display: true, text: "가중 기여 점수 (합계 0~100)" } },
      },
    },
  });
}

function renderRecRadarChart(top3) {
  destroyChart("recRadar");
  const domainKeys = Object.keys(STATE.metadata.domain_labels);
  const ctx = document.getElementById("recRadarChart");
  STATE.charts.recRadar = new Chart(ctx, {
    type: "radar",
    data: {
      labels: domainKeys.map((k) => STATE.metadata.domain_labels[k]),
      datasets: top3.map((it, i) => ({
        label: `${it.rank}위 ${it.short_name}`,
        data: domainKeys.map((k) => it.domain_scores[k] ?? 0),
        borderColor: PALETTE[i % PALETTE.length],
        backgroundColor: PALETTE[i % PALETTE.length] + "22",
      })),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: { r: { min: 0, max: 100 } },
    },
  });
}

function renderRecommendMap(top5) {
  const container = document.getElementById("recommendMap");
  if (!STATE.maps.recommend) {
    STATE.maps.recommend = L.map(container).setView([36.3, 127.8], 7);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      maxZoom: 18,
    }).addTo(STATE.maps.recommend);
    STATE.maps.recLayer = L.layerGroup().addTo(STATE.maps.recommend);
  }
  const layer = STATE.maps.recLayer;
  layer.clearLayers();
  top5.forEach((item) => {
    const marker = L.circleMarker([item.lat, item.lng], {
      radius: 15 - item.rank * 1.5,
      color: "#16324f",
      fillColor: "#4a7c59",
      fillOpacity: 0.8,
      weight: 2,
    }).addTo(layer);
    marker.bindPopup(`<b>${item.rank}위 ${item.region}</b><br/>종합 적합도: ${fmt(item.total_score, 1)}점`);
  });
}

async function loadSensitivity() {
  const targetDomain = document.getElementById("sensitivityDomainSelect").value || "housing";
  try {
    const sens = await apiPost("/api/sensitivity", {
      weights: STATE.weights,
      target_domain: targetDomain,
    });
    const tbody = document.querySelector("#sensitivityTable tbody");
    tbody.innerHTML = sens.scenarios
      .map(
        (sc) => `
        <tr>
          <td><b>${sc.target_weight_pct}%</b></td>
          ${sc.top5.map((x) => `<td>${x.short_name} (${fmt(x.total_score, 1)})</td>`).join("")}
        </tr>
      `
      )
      .join("");
  } catch (err) {
    console.error("[ERROR] 민감도 분석 실패:", err);
  }
}

function showBoxError(id, msg) {
  const el = document.getElementById(id);
  el.textContent = msg;
  el.classList.remove("hidden");
}
function hideBoxError(id) {
  const el = document.getElementById(id);
  el.textContent = "";
  el.classList.add("hidden");
}

function renderScoringBasis(meta) {
  const tbody = document.querySelector("#scoringBasisTable tbody");
  if (!tbody || !meta?.domain_metrics) return;
  const rows = [];
  Object.entries(meta.domain_metrics).forEach(([dk, specs]) => {
    const label = meta.domain_labels?.[dk] || dk;
    specs.forEach((sp) => {
      rows.push(`
        <tr>
          <td><b>${label}</b></td>
          <td>${sp.label}</td>
          <td>${sp.higher_is_better ? "높을수록 우수 (+)" : "낮을수록 우수 (-)"}</td>
        </tr>
      `);
    });
  });
  tbody.innerHTML = rows.join("");
}

function renderTab4DataManagement(meta) {
  const pipeMeta = document.getElementById("dataPipelineMeta");
  const rawList = meta?.scan_info?.raw_files || [];
  if (pipeMeta) {
    pipeMeta.textContent = `기준연도: ${meta.base_year || "2024"} · 분석 지역: ${meta.admin_unit || "17개 시도"} · 생성 시각: ${meta.generated_at || "-"}`;
  }
  const countBadge = document.getElementById("rawFileCountBadge");
  if (countBadge) countBadge.textContent = `${rawList.length}종`;

  const apiTbody = document.querySelector("#apiKeyStatusTable tbody");
  if (apiTbody && meta?.api_keys_status) {
    apiTbody.innerHTML = meta.api_keys_status
      .map(
        (k) => `
        <tr>
          <td>${k.name}</td>
          <td><span class="${k.configured ? "budget-ok" : "budget-warn"}">${k.configured ? "✅ 연동 완료" : "미등록"}</span></td>
        </tr>
      `
      )
      .join("");
  }

  const rawTbody = document.querySelector("#rawFilesTable tbody");
  if (rawTbody) {
    rawTbody.innerHTML = rawList
      .map((rf, idx) => {
        const kb = (Number(rf.size_bytes || 0) / 1024).toFixed(1);
        return `
          <tr>
            <td>${idx + 1}</td>
            <td><code>${rf.filename}</code></td>
            <td>${rf.encoding || "-"}</td>
            <td>${rf.row_count ?? "-"} × ${rf.col_count ?? "-"}</td>
            <td>${kb} KB</td>
          </tr>
        `;
      })
      .join("");
  }
}

function initTab4Controls(meta) {
  renderTab4DataManagement(meta);

  const reproBtn = document.getElementById("reprocessDataBtn");
  if (reproBtn) {
    reproBtn.addEventListener("click", async () => {
      const notice = document.getElementById("dataMgmtNotice");
      reproBtn.disabled = true;
      reproBtn.textContent = "재처리 중...";
      try {
        await apiPost("/api/data/reprocess", {});
        const newMeta = await apiGet("/api/metadata");
        STATE.metadata = newMeta;
        renderTab4DataManagement(newMeta);
        document.getElementById("dataStatusPill").textContent = `로컬 데이터 ${newMeta.scan_info?.raw_files?.length || 0}개 · 17개 시도 (${newMeta.base_year} 기준)`;
        if (notice) {
          notice.textContent = `원천 데이터 재처리가 완료되었습니다. (${newMeta.generated_at})`;
          notice.classList.remove("hidden");
        }
        await Promise.all([loadTab1Data(), runCompare(), runRecommend()]);
      } catch (err) {
        showBoxError("dataMgmtNotice", `재처리 실패: ${err.message}`);
      } finally {
        reproBtn.disabled = false;
        reproBtn.textContent = "원천 데이터 재처리 실행";
      }
    });
  }

  const upBtn = document.getElementById("uploadCsvBtn");
  if (upBtn) {
    upBtn.addEventListener("click", async () => {
      const input = document.getElementById("csvUploadInput");
      const file = input?.files?.[0];
      if (!file) {
        showBoxError("dataMgmtNotice", "업로드할 CSV 파일을 먼저 선택해 주세요.");
        return;
      }
      upBtn.disabled = true;
      upBtn.textContent = "업로드 및 반영 중...";
      try {
        const fd = new FormData();
        fd.append("file", file);
        const resp = await fetch("/api/data/upload", { method: "POST", body: fd });
        const json = await resp.json();
        if (!resp.ok || !json.ok) throw new Error(json.error || "업로드 실패");
        const newMeta = await apiGet("/api/metadata");
        STATE.metadata = newMeta;
        renderTab4DataManagement(newMeta);
        const notice = document.getElementById("dataMgmtNotice");
        if (notice) {
          notice.textContent = `'${json.data.filename}' 업로드 및 전처리 반영 완료!`;
          notice.classList.remove("hidden");
        }
        await Promise.all([loadTab1Data(), runCompare(), runRecommend()]);
      } catch (err) {
        showBoxError("dataMgmtNotice", `업로드 실패: ${err.message}`);
      } finally {
        upBtn.disabled = false;
        upBtn.textContent = "새 KOSIS CSV 업로드 및 반영";
      }
    });
  }
}

function formatChatMarkdown(txt) {
  return String(txt || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/`(.+?)`/g, "<code>$1</code>");
}

function initChatbot() {
  const fab = document.getElementById("chatFab");
  const drawer = document.getElementById("chatDrawer");
  const closeBtn = document.getElementById("chatCloseBtn");
  const form = document.getElementById("chatForm");
  const input = document.getElementById("chatInput");
  const msgs = document.getElementById("chatMessages");
  const sugBox = document.getElementById("chatSuggestions");
  if (!fab || !drawer || !form) return;

  const defaultSugs = [
    "균형형 기준 추천 TOP 5 알려줘",
    "서울과 경기도 비교해줘",
    "전세 3억원으로 가능한 지역은?",
    "2025년 영유아 순유입 1위는 어디야?",
  ];

  function renderSugs(list) {
    if (!sugBox) return;
    sugBox.innerHTML = (list || defaultSugs)
      .slice(0, 4)
      .map((q) => `<button type="button" class="chat-chip">${q}</button>`)
      .join("");
    sugBox.querySelectorAll(".chat-chip").forEach((btn) => {
      btn.addEventListener("click", () => sendQuestion(btn.textContent));
    });
  }

  function appendMsg(role, html) {
    const div = document.createElement("div");
    div.className = `chat-msg ${role}`;
    div.innerHTML = html;
    msgs.appendChild(div);
    msgs.scrollTop = msgs.scrollHeight;
  }

  async function sendQuestion(q) {
    const text = (q || "").trim();
    if (!text) return;
    appendMsg("user", formatChatMarkdown(text));
    if (input) input.value = "";
    try {
      const res = await apiPost("/api/chat", { question: text });
      appendMsg("bot", formatChatMarkdown(res.answer));
      if (res.suggestions) renderSugs(res.suggestions);
    } catch (err) {
      appendMsg("bot", `오류가 발생했습니다: ${err.message}`);
    }
  }

  fab.addEventListener("click", () => {
    drawer.classList.toggle("hidden");
    if (!drawer.classList.contains("hidden") && input) input.focus();
  });
  if (closeBtn) closeBtn.addEventListener("click", () => drawer.classList.add("hidden"));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    sendQuestion(input.value);
  });
  renderSugs(defaultSugs);
}
