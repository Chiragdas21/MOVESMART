const originSelect = document.getElementById("origin");
const destinationSelect = document.getElementById("destination");
const modeSelect = document.getElementById("mode");
const travelTimeSelect = document.getElementById("travelTime");
const userTypeSelect = document.getElementById("userType");
const routeBtn = document.getElementById("routeBtn");
const errorBox = document.getElementById("errorBox");
const resultPanel = document.getElementById("resultPanel");
const etaValue = document.getElementById("etaValue");
const distanceValue = document.getElementById("distanceValue");
const scoreValue = document.getElementById("scoreValue");
const modeValue = document.getElementById("modeValue");
const pathChips = document.getElementById("pathChips");
const segmentsTableBody = document.getElementById("segmentsTableBody");
const alertsList = document.getElementById("alertsList");
const cacheIndicator = document.getElementById("cacheIndicator");
const healthStatus = document.getElementById("healthStatus");
const explanationList = document.getElementById("explanationList");
const comparisonCards = document.getElementById("comparisonCards");

function showError(message) {
    errorBox.textContent = message;
    errorBox.classList.remove("hidden");
}

function hideError() {
    errorBox.textContent = "";
    errorBox.classList.add("hidden");
}

function clearResults() {
    resultPanel.classList.add("hidden");
    pathChips.replaceChildren();
    segmentsTableBody.replaceChildren();
    alertsList.replaceChildren();
    explanationList.replaceChildren();
    comparisonCards.replaceChildren();
}

function createOption(value) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = value;
    return option;
}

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
    hideError();
    clearResults();

    try {
        const response = await fetch("/api/locations");
        const data = await parseJsonSafely(response);

        if (!response.ok) {
            throw new Error(data.error || "Failed to fetch locations");
        }

        originSelect.replaceChildren();
        destinationSelect.replaceChildren();

        if (!Array.isArray(data.locations) || data.locations.length < 2) {
            throw new Error("Not enough locations configured");
        }

        data.locations.forEach((location, index) => {
            originSelect.appendChild(createOption(location));
            destinationSelect.appendChild(createOption(location));
            if (index === 0) originSelect.value = location;
            if (index === 1) destinationSelect.value = location;
        });

        routeBtn.disabled = false;
    } catch (error) {
        showError(error.message);
        routeBtn.disabled = true;
    }
}

function renderPath(path) {
    pathChips.replaceChildren();
    for (const step of path) {
        const chip = document.createElement("span");
        chip.className = "path-chip";
        chip.textContent = step;
        pathChips.appendChild(chip);
    }
}

function renderSegments(segments) {
    segmentsTableBody.replaceChildren();
    for (const segment of segments) {
        const row = document.createElement("tr");
        const fields = [
            segment.start,
            segment.end,
            Number(segment.distance_km).toFixed(2),
            Number(segment.congestion).toFixed(2),
            Number(segment.safety).toFixed(2),
            Number(segment.score).toFixed(2)
        ];
        for (const value of fields) {
            const cell = document.createElement("td");
            cell.textContent = value;
            row.appendChild(cell);
        }
        segmentsTableBody.appendChild(row);
    }
}

function renderAlerts(alerts) {
    alertsList.replaceChildren();

    if (!alerts.length) {
        const card = document.createElement("div");
        card.className = "alert-item";

        const head = document.createElement("div");
        head.className = "alert-head";

        const title = document.createElement("span");
        title.textContent = "No active alerts on this route";

        const sev = document.createElement("span");
        sev.className = "severity-pill";
        sev.textContent = "clear";

        const body = document.createElement("div");
        body.textContent = "Your selected route currently has no recorded alert conditions.";

        head.appendChild(title);
        head.appendChild(sev);
        card.appendChild(head);
        card.appendChild(body);
        alertsList.appendChild(card);
        return;
    }

    for (const alert of alerts) {
        const card = document.createElement("div");
        card.className = "alert-item";

        const head = document.createElement("div");
        head.className = "alert-head";

        const loc = document.createElement("span");
        loc.textContent = alert.location;

        const sev = document.createElement("span");
        sev.className = "severity-pill";
        sev.textContent = alert.severity;

        const body = document.createElement("div");
        body.textContent = alert.message;

        head.appendChild(loc);
        head.appendChild(sev);
        card.appendChild(head);
        card.appendChild(body);
        alertsList.appendChild(card);
    }
}

function renderExplanation(lines) {
    explanationList.replaceChildren();
    for (const line of lines) {
        const item = document.createElement("li");
        item.textContent = line;
        explanationList.appendChild(item);
    }
}

function renderComparisons(comparisons) {
    comparisonCards.replaceChildren();

    for (const item of comparisons) {
        const card = document.createElement("div");
        card.className = "comparison-card";

        const title = document.createElement("span");
        title.textContent = item.mode;

        const eta = document.createElement("strong");
        eta.textContent = `${item.eta_minutes} min`;

        const sub = document.createElement("div");
        sub.textContent = `${Number(item.total_distance_km).toFixed(2)} km • score ${Number(item.route_score).toFixed(2)}`;

        card.appendChild(title);
        card.appendChild(eta);
        card.appendChild(sub);
        comparisonCards.appendChild(card);
    }
}

async function analyzeRoute() {
    hideError();
    clearResults();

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
            headers: { "Content-Type": "application/json" },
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

        renderExplanation(data.explanation || []);
        renderComparisons(data.comparisons || []);
        renderPath(data.path);
        renderSegments(data.segments);
        renderAlerts(data.alerts);

        resultPanel.classList.remove("hidden");
    } catch (error) {
        showError(error.message);
    } finally {
        routeBtn.disabled = false;
        routeBtn.textContent = "Analyze Route";
    }
}

routeBtn.addEventListener("click", analyzeRoute);
loadHealth();
loadLocations();