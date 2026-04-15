const LOCATION_COORDS = {
    "Metro Station": [12.9716, 77.5946],
    "Tech Park": [12.9784, 77.6408],
    "City Mall": [12.9352, 77.6245],
    "River Bridge": [12.9487, 77.6709],
    "Airport": [13.1986, 77.7066],
    "University": [13.0108, 77.5660],
    "Old Town": [12.9601, 77.5830]
};

const OFFLINE_POINTS = {
    "Metro Station": { x: 140, y: 520 },
    "Tech Park": { x: 360, y: 330 },
    "City Mall": { x: 560, y: 270 },
    "River Bridge": { x: 720, y: 420 },
    "Airport": { x: 900, y: 180 },
    "University": { x: 260, y: 160 },
    "Old Town": { x: 540, y: 540 }
};

const BASE_SEGMENTS = [
    ["Metro Station", "Tech Park"],
    ["Tech Park", "City Mall"],
    ["City Mall", "River Bridge"],
    ["River Bridge", "Airport"],
    ["Tech Park", "Airport"],
    ["Metro Station", "University"],
    ["University", "Old Town"],
    ["Old Town", "River Bridge"],
    ["City Mall", "Airport"]
];

const originSelect = document.getElementById("origin");
const destinationSelect = document.getElementById("destination");
const modeSelect = document.getElementById("mode");
const travelTimeSelect = document.getElementById("travelTime");
const userTypeSelect = document.getElementById("userType");
const routeBtn = document.getElementById("routeBtn");
const errorBox = document.getElementById("errorBox");
const etaValue = document.getElementById("etaValue");
const distanceValue = document.getElementById("distanceValue");
const scoreValue = document.getElementById("scoreValue");
const modeValue = document.getElementById("modeValue");
const pathChips = document.getElementById("pathChips");
const segmentsTableBody = document.getElementById("segmentsTableBody");
const alertsList = document.getElementById("alertsList");
const cacheIndicator = document.getElementById("cacheIndicator");
const healthStatus = document.getElementById("healthStatus");
const networkStatus = document.getElementById("networkStatus");
const explanationList = document.getElementById("explanationList");
const comparisonCards = document.getElementById("comparisonCards");
const pathReadout = document.getElementById("pathReadout");
const mapModeBadge = document.getElementById("mapModeBadge");
const leafletMapEl = document.getElementById("leafletMap");
const offlineMapEl = document.getElementById("offlineMap");
const offlineMapSvg = document.getElementById("offlineMapSvg");

let map;
let tileLayer;
let mapObjects = [];
let forceOfflineMap = false;

function showError(message) {
    errorBox.textContent = message;
    errorBox.classList.remove("hidden");
}

function hideError() {
    errorBox.textContent = "";
    errorBox.classList.add("hidden");
}

function createOption(value) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = value;
    return option;
}

function setNetworkStatus() {
    networkStatus.textContent = navigator.onLine ? "Network: online" : "Network: offline";
}

window.addEventListener("online", () => {
    forceOfflineMap = false;
    setNetworkStatus();
});

window.addEventListener("offline", () => {
    forceOfflineMap = true;
    setNetworkStatus();
});

async function parseJsonSafely(response) {
    const text = await response.text();
    try {
        return JSON.parse(text);
    } catch {
        throw new Error(`Unexpected response format (${response.status})`);
    }
}

async function loadHealth() {
    try {
        const response = await fetch("/api/health");
        const data = await parseJsonSafely(response);
        healthStatus.textContent = `${data.service} • ${data.database}`;
    } catch {
        healthStatus.textContent = "Service unavailable";
    }
}

async function loadLocations() {
    try {
        const response = await fetch("/api/locations");
        const data = await parseJsonSafely(response);

        if (!response.ok) {
            throw new Error(data.error || "Failed to fetch locations");
        }

        originSelect.replaceChildren();
        destinationSelect.replaceChildren();

        for (const location of data.locations) {
            originSelect.appendChild(createOption(location));
            destinationSelect.appendChild(createOption(location));
        }

        originSelect.value = "Metro Station";
        destinationSelect.value = "Airport";
    } catch (error) {
        showError(error.message);
        routeBtn.disabled = true;
    }
}

function initLeafletMap() {
    map = L.map("leafletMap", {
        zoomControl: true,
        attributionControl: true
    }).setView([12.9716, 77.5946], 11);

    tileLayer = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "&copy; OpenStreetMap contributors"
    });

    tileLayer.on("tileerror", () => {
        forceOfflineMap = true;
        mapModeBadge.textContent = "Map mode: offline fallback";
        showOfflineMap();
    });

    tileLayer.addTo(map);
}

function clearMapObjects() {
    for (const obj of mapObjects) {
        if (map && obj) {
            map.removeLayer(obj);
        }
    }
    mapObjects = [];
}

function makeDivIcon(className) {
    return L.divIcon({
        className: "",
        html: `<div class="custom-map-marker ${className}"></div>`,
        iconSize: [18, 18],
        iconAnchor: [9, 9]
    });
}

function showLeafletMap() {
    leafletMapEl.classList.remove("hidden");
    offlineMapEl.classList.add("hidden");
    mapModeBadge.textContent = "Map mode: geographic";
    if (map) {
        setTimeout(() => map.invalidateSize(), 100);
    }
}

function showOfflineMap() {
    leafletMapEl.classList.add("hidden");
    offlineMapEl.classList.remove("hidden");
    mapModeBadge.textContent = "Map mode: offline fallback";
}

function drawRouteOnLeaflet(result) {
    if (!map) return;

    clearMapObjects();

    const pathCoords = result.path
        .map(name => LOCATION_COORDS[name])
        .filter(Boolean);

    if (pathCoords.length < 2) {
        forceOfflineMap = true;
        drawOfflineMap(result);
        showOfflineMap();
        return;
    }

    const polyline = L.polyline(pathCoords, {
        color: "#22d3ee",
        weight: 6,
        opacity: 0.92
    }).addTo(map);

    mapObjects.push(polyline);

    result.path.forEach((name, index) => {
        const coords = LOCATION_COORDS[name];
        if (!coords) return;

        let className = "marker-mid";
        if (index === 0) className = "marker-start";
        if (index === result.path.length - 1) className = "marker-end";

        const marker = L.marker(coords, {
            icon: makeDivIcon(className)
        }).addTo(map);

        marker.bindPopup(`<b>${name}</b>`);
        mapObjects.push(marker);
    });

    map.fitBounds(polyline.getBounds(), { padding: [40, 40] });
    showLeafletMap();
}

function createSvg(tag, attrs = {}) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
    return el;
}

function drawOfflineMap(result) {
    offlineMapSvg.innerHTML = "";

    const defs = createSvg("defs");
    const filter = createSvg("filter", { id: "glow" });
    filter.appendChild(createSvg("feGaussianBlur", { stdDeviation: "4", result: "blur" }));
    defs.appendChild(filter);
    offlineMapSvg.appendChild(defs);

    const blocks = [
        [80, 80, 120, 90], [250, 70, 150, 80], [440, 100, 120, 70], [620, 90, 140, 80],
        [180, 420, 120, 80], [420, 410, 160, 90], [760, 360, 120, 80], [760, 110, 110, 70]
    ];

    blocks.forEach(([x, y, w, h]) => {
        offlineMapSvg.appendChild(createSvg("rect", {
            x, y, width: w, height: h, rx: 18,
            fill: "rgba(255,255,255,0.035)",
            stroke: "rgba(255,255,255,0.06)"
        }));
    });

    for (const [start, end] of BASE_SEGMENTS) {
        const a = OFFLINE_POINTS[start];
        const b = OFFLINE_POINTS[end];
        offlineMapSvg.appendChild(createSvg("line", {
            x1: a.x, y1: a.y, x2: b.x, y2: b.y,
            stroke: "rgba(255,255,255,0.18)",
            "stroke-width": "16",
            "stroke-linecap": "round"
        }));
        offlineMapSvg.appendChild(createSvg("line", {
            x1: a.x, y1: a.y, x2: b.x, y2: b.y,
            stroke: "rgba(255,255,255,0.06)",
            "stroke-width": "4",
            "stroke-linecap": "round",
            "stroke-dasharray": "8 10"
        }));
    }

    if (result) {
        for (const seg of result.segments) {
            const a = OFFLINE_POINTS[seg.start];
            const b = OFFLINE_POINTS[seg.end];

            offlineMapSvg.appendChild(createSvg("line", {
                x1: a.x, y1: a.y, x2: b.x, y2: b.y,
                stroke: "#22d3ee",
                "stroke-width": "18",
                "stroke-linecap": "round",
                filter: "url(#glow)",
                opacity: "0.95"
            }));

            offlineMapSvg.appendChild(createSvg("line", {
                x1: a.x, y1: a.y, x2: b.x, y2: b.y,
                stroke: "#ffffff",
                "stroke-width": "4",
                "stroke-linecap": "round",
                "stroke-dasharray": "10 12",
                opacity: "0.85"
            }));
        }
    }

    const routeSet = new Set(result ? result.path : []);
    Object.entries(OFFLINE_POINTS).forEach(([name, point]) => {
        const isStart = result && name === result.path[0];
        const isEnd = result && name === result.path[result.path.length - 1];
        const fill = isStart ? "#10b981" : isEnd ? "#f97316" : routeSet.has(name) ? "#22d3ee" : "#60a5fa";
        const radius = isStart || isEnd ? 13 : 9;

        offlineMapSvg.appendChild(createSvg("circle", {
            cx: point.x, cy: point.y, r: radius + 7,
            fill: "rgba(255,255,255,0.08)"
        }));

        offlineMapSvg.appendChild(createSvg("circle", {
            cx: point.x, cy: point.y, r: radius,
            fill,
            stroke: "#fff",
            "stroke-width": "2"
        }));

        const width = Math.max(74, name.length * 7.3);
        offlineMapSvg.appendChild(createSvg("rect", {
            x: point.x + 12, y: point.y - 26,
            width, height: 24, rx: 10,
            fill: "rgba(8,17,32,0.82)",
            stroke: "rgba(255,255,255,0.14)"
        }));

        const label = createSvg("text", {
            x: point.x + 22,
            y: point.y - 10,
            fill: "#eef5ff",
            "font-size": "13",
            "font-weight": "700"
        });
        label.textContent = name;
        offlineMapSvg.appendChild(label);
    });

    showOfflineMap();
}

function renderPath(path) {
    pathChips.replaceChildren();
    path.forEach(step => {
        const chip = document.createElement("span");
        chip.className = "path-chip";
        chip.textContent = step;
        pathChips.appendChild(chip);
    });
}

function renderSegments(segments) {
    segmentsTableBody.replaceChildren();
    segments.forEach(segment => {
        const row = document.createElement("tr");
        [
            segment.start,
            segment.end,
            Number(segment.distance_km).toFixed(2),
            Number(segment.congestion).toFixed(2),
            Number(segment.safety).toFixed(2),
            Number(segment.score).toFixed(2)
        ].forEach(value => {
            const cell = document.createElement("td");
            cell.textContent = value;
            row.appendChild(cell);
        });
        segmentsTableBody.appendChild(row);
    });
}

function renderAlerts(alerts) {
    alertsList.replaceChildren();

    if (!alerts.length) {
        const card = document.createElement("div");
        card.className = "alert-item";
        card.innerHTML = `
      <div class="alert-head">
        <span>No active alerts on this route</span>
        <span class="severity-pill">clear</span>
      </div>
      <div>Your selected route currently has no recorded alert conditions.</div>
    `;
        alertsList.appendChild(card);
        return;
    }

    alerts.forEach(alert => {
        const card = document.createElement("div");
        card.className = "alert-item";
        card.innerHTML = `
      <div class="alert-head">
        <span>${alert.location}</span>
        <span class="severity-pill">${alert.severity}</span>
      </div>
      <div>${alert.message}</div>
    `;
        alertsList.appendChild(card);
    });
}

function renderExplanation(lines) {
    explanationList.replaceChildren();
    lines.forEach(line => {
        const li = document.createElement("li");
        li.textContent = line;
        explanationList.appendChild(li);
    });
}

function renderComparisons(comparisons) {
    comparisonCards.replaceChildren();
    comparisons.forEach(item => {
        const card = document.createElement("div");
        card.className = "comparison-card";
        card.innerHTML = `
      <span>${item.mode}</span>
      <strong>${item.eta_minutes} min</strong>
      <div>${Number(item.total_distance_km).toFixed(2)} km • score ${Number(item.route_score).toFixed(2)}</div>
    `;
        comparisonCards.appendChild(card);
    });
}

async function analyzeRoute() {
    hideError();

    const origin = originSelect.value;
    const destination = destinationSelect.value;
    const mode = modeSelect.value;
    const travel_time = travelTimeSelect.value;
    const user_type = userTypeSelect.value;

    if (!origin || !destination) {
        showError("Please select both origin and destination.");
        return;
    }

    if (origin === destination) {
        showError("Origin and destination must be different.");
        return;
    }

    routeBtn.disabled = true;
    routeBtn.textContent = "Analyzing...";

    try {
        const response = await fetch("/api/route", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({ origin, destination, mode, travel_time, user_type })
        });

        const data = await parseJsonSafely(response);

        if (!response.ok) {
            throw new Error(data.detail || data.error || "Failed to analyze route");
        }

        etaValue.textContent = `${data.eta_minutes} min`;
        distanceValue.textContent = `${Number(data.total_distance_km).toFixed(2)} km`;
        scoreValue.textContent = Number(data.route_score).toFixed(2);
        modeValue.textContent = data.mode;
        cacheIndicator.textContent = data.cache_hit ? "Cache hit" : "Fresh computation";
        pathReadout.textContent = data.path.join(" → ");

        renderExplanation(data.explanation || []);
        renderComparisons(data.comparisons || []);
        renderPath(data.path);
        renderSegments(data.segments);
        renderAlerts(data.alerts || []);

        const canUseGeographicMap =
            !forceOfflineMap &&
            navigator.onLine &&
            typeof L !== "undefined" &&
            data.path.every(name => LOCATION_COORDS[name]);

        if (canUseGeographicMap) {
            drawRouteOnLeaflet(data);
        } else {
            drawOfflineMap(data);
        }
    } catch (error) {
        showError(error.message);
        drawOfflineMap(null);
    } finally {
        routeBtn.disabled = false;
        routeBtn.textContent = "Analyze Route";
    }
}

if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
        navigator.serviceWorker.register("/static/sw.js").catch(() => { });
    });
}

setNetworkStatus();
initLeafletMap();
loadHealth();
loadLocations();
routeBtn.addEventListener("click", analyzeRoute);