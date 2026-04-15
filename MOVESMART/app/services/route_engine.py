import copy
import heapq
import math
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Any

CACHE: dict[str, tuple[dict[str, Any], float]] = {}
CACHE_LOCK = Lock()
CACHE_TTL_SECONDS = 30
CACHE_MAX_ENTRIES = 256


def _cache_key(
    origin: str,
    destination: str,
    mode: str,
    graph_signature: str,
    travel_time: str,
    user_type: str,
) -> str:
    return (
        f"{origin.casefold()}|{destination.casefold()}|{mode}|"
        f"{graph_signature}|{travel_time}|{user_type}"
    )


def _prune_cache() -> None:
    now = time.time()
    expired_keys = [key for key, (_, ts) in CACHE.items() if now - ts > CACHE_TTL_SECONDS]
    for key in expired_keys:
        CACHE.pop(key, None)

    overflow = len(CACHE) - CACHE_MAX_ENTRIES
    if overflow > 0:
        oldest = sorted(CACHE.items(), key=lambda item: item[1][1])[:overflow]
        for key, _ in oldest:
            CACHE.pop(key, None)


def _get_cached(key: str):
    with CACHE_LOCK:
        item = CACHE.get(key)
        if not item:
            return None

        data, ts = item
        if time.time() - ts > CACHE_TTL_SECONDS:
            CACHE.pop(key, None)
            return None

        cloned = copy.deepcopy(data)
        cloned["cache_hit"] = True
        return cloned


def _set_cached(key: str, value: dict[str, Any]) -> None:
    with CACHE_LOCK:
        CACHE[key] = (copy.deepcopy(value), time.time())
        _prune_cache()


def calculate_score(distance: float, congestion: float, safety: float, mode: str) -> float:
    if mode == "fastest":
        return distance * congestion
    if mode == "safest":
        return distance * (2.0 - safety)
    return distance * ((0.65 * congestion) + (0.35 * (2.0 - safety)))


def estimate_eta_minutes(distance: float, average_congestion: float) -> int:
    eta = distance * 2.7 * average_congestion
    return max(1, int(math.ceil(eta)))


def apply_context_adjustments(
    segment: dict[str, Any],
    travel_time: str,
    user_type: str,
) -> dict[str, Any]:
    start = str(segment["start"])
    end = str(segment["end"])
    distance = float(segment["distance"])
    congestion = float(segment["congestion"])
    safety = float(segment["safety"])
    bidirectional = int(segment["bidirectional"])

    text = f"{start} {end}".casefold()

    if travel_time == "morning_peak":
        if "tech park" in text or "metro station" in text:
            congestion *= 1.22
        if "university" in text:
            congestion *= 1.10
    elif travel_time == "evening_rush":
        if "city mall" in text or "tech park" in text:
            congestion *= 1.25
        if "airport" in text:
            congestion *= 1.08
    elif travel_time == "night":
        if "old town" in text or "river bridge" in text:
            safety *= 0.82
        congestion *= 0.88
    elif travel_time == "afternoon":
        if "city mall" in text:
            congestion *= 1.08

    if user_type == "student":
        if "university" in text or "metro station" in text:
            safety = min(1.0, safety * 1.05)
    elif user_type == "office_commuter":
        if "tech park" in text:
            congestion *= 1.08
    elif user_type == "solo_traveler":
        if travel_time == "night" and ("old town" in text or "river bridge" in text):
            safety *= 0.85

    congestion = max(0.5, min(3.0, congestion))
    safety = max(0.0, min(1.0, safety))

    return {
        "start": start,
        "end": end,
        "distance": distance,
        "congestion": congestion,
        "safety": safety,
        "bidirectional": bidirectional,
    }


def build_graph(segments: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    graph = defaultdict(list)
    seen_directed_edges: set[tuple[str, str]] = set()

    for segment in segments:
        required = {"start", "end", "distance", "congestion", "safety", "bidirectional"}
        if not required.issubset(segment):
            raise ValueError("Malformed segment data")

        start = str(segment["start"]).strip()
        end = str(segment["end"]).strip()
        distance = float(segment["distance"])
        congestion = float(segment["congestion"])
        safety = float(segment["safety"])
        bidirectional = int(segment["bidirectional"])

        if not start or not end or start.casefold() == end.casefold():
            raise ValueError("Invalid segment endpoints")
        if distance <= 0:
            raise ValueError("Invalid segment distance")
        if not (0.5 <= congestion <= 3.0):
            raise ValueError("Invalid segment congestion")
        if not (0.0 <= safety <= 1.0):
            raise ValueError("Invalid segment safety")
        if bidirectional not in (0, 1):
            raise ValueError("Invalid segment direction flag")

        edge = (start.casefold(), end.casefold())
        if edge in seen_directed_edges:
            raise ValueError(f"Duplicate directed edge detected: {start} -> {end}")
        seen_directed_edges.add(edge)

        graph[start].append(
            {
                "to": end,
                "distance": distance,
                "congestion": congestion,
                "safety": safety,
            }
        )
        graph.setdefault(end, [])

        if bidirectional == 1:
            reverse_edge = (end.casefold(), start.casefold())
            if reverse_edge in seen_directed_edges:
                raise ValueError(f"Duplicate directed edge detected: {end} -> {start}")
            seen_directed_edges.add(reverse_edge)

            graph[end].append(
                {
                    "to": start,
                    "distance": distance,
                    "congestion": congestion,
                    "safety": safety,
                }
            )

    if not graph:
        raise ValueError("Graph is empty")

    return dict(graph)


def graph_has_any_route(graph: dict[str, list[dict[str, Any]]]) -> bool:
    if len(graph) < 2:
        return False

    for origin in graph:
        visited = {origin}
        queue = deque([origin])

        while queue:
            node = queue.popleft()
            for edge in graph[node]:
                neighbor = edge["to"]
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)

        if len(visited) > 1:
            return True

    return False


def _run_route(
    segments: list[dict[str, Any]],
    origin: str,
    destination: str,
    mode: str,
) -> dict[str, Any] | None:
    graph = build_graph(segments)

    if origin not in graph or destination not in graph:
        return None

    distances = {node: float("inf") for node in graph}
    previous: dict[str, tuple[str, dict[str, Any]]] = {}
    distances[origin] = 0.0
    heap: list[tuple[float, str]] = [(0.0, origin)]

    while heap:
        current_cost, node = heapq.heappop(heap)
        if current_cost > distances[node]:
            continue

        if node == destination:
            break

        for edge in graph[node]:
            neighbor = edge["to"]
            score = calculate_score(
                edge["distance"],
                edge["congestion"],
                edge["safety"],
                mode,
            )
            new_cost = current_cost + score

            if new_cost < distances[neighbor]:
                distances[neighbor] = new_cost
                previous[neighbor] = (node, edge)
                heapq.heappush(heap, (new_cost, neighbor))

    if distances[destination] == float("inf"):
        return None

    path: list[str] = []
    segment_rows: list[dict[str, Any]] = []
    node = destination

    while node != origin:
        if node not in previous:
            return None

        prev_node, edge = previous[node]
        path.append(node)
        segment_rows.append(
            {
                "start": prev_node,
                "end": node,
                "distance_km": round(edge["distance"], 2),
                "congestion": round(edge["congestion"], 2),
                "safety": round(edge["safety"], 2),
                "score": round(
                    calculate_score(
                        edge["distance"],
                        edge["congestion"],
                        edge["safety"],
                        mode,
                    ),
                    2,
                ),
            }
        )
        node = prev_node

    path.append(origin)
    path.reverse()
    segment_rows.reverse()

    if not segment_rows:
        return None

    total_distance = round(sum(row["distance_km"] for row in segment_rows), 2)
    avg_congestion = sum(row["congestion"] for row in segment_rows) / len(segment_rows)

    return {
        "eta_minutes": estimate_eta_minutes(total_distance, avg_congestion),
        "total_distance_km": total_distance,
        "route_score": round(distances[destination], 2),
        "path": path,
        "segments": segment_rows,
    }


def generate_explanation(
    selected_mode: str,
    selected_result: dict[str, Any],
    comparisons: list[dict[str, Any]],
    alerts: list[dict[str, Any]],
    travel_time: str,
    user_type: str,
) -> list[str]:
    lines: list[str] = []

    lines.append(
        f"Recommended for a {user_type.replace('_', ' ')} during {travel_time.replace('_', ' ')} conditions."
    )

    if alerts:
        high_count = sum(1 for alert in alerts if alert["severity"] == "high")
        if high_count:
            lines.append(f"This route is aware of {high_count} high-severity alert zone(s) on the path.")
        else:
            lines.append("This route avoids the most critical risk patterns compared with likely alternatives.")
    else:
        lines.append("No active alerts are currently recorded on the selected route.")

    fastest = next((item for item in comparisons if item["mode"] == "fastest"), None)
    safest = next((item for item in comparisons if item["mode"] == "safest"), None)

    if selected_mode == "balanced" and fastest and safest:
        lines.append(
            f"It balances efficiency and safety between the fastest option ({fastest['eta_minutes']} min) "
            f"and the safest option ({safest['eta_minutes']} min)."
        )
    elif selected_mode == "fastest":
        lines.append("This route is optimized to reduce delay and travel time.")
    elif selected_mode == "safest":
        lines.append("This route is optimized to reduce exposure to lower-safety segments.")

    avg_safety = sum(seg["safety"] for seg in selected_result["segments"]) / len(selected_result["segments"])
    avg_congestion = sum(seg["congestion"] for seg in selected_result["segments"]) / len(selected_result["segments"])

    lines.append(
        f"Average route conditions: congestion {avg_congestion:.2f}, safety {avg_safety:.2f}."
    )

    return lines


def analyze_route_bundle(
    base_segments: list[dict[str, Any]],
    origin: str,
    destination: str,
    selected_mode: str,
    graph_signature: str,
    travel_time: str,
    user_type: str,
    alerts: list[dict[str, Any]],
) -> dict[str, Any] | None:
    adjusted_segments = [
        apply_context_adjustments(segment, travel_time=travel_time, user_type=user_type)
        for segment in base_segments
    ]

    cache_key = _cache_key(
        origin=origin,
        destination=destination,
        mode=selected_mode,
        graph_signature=graph_signature,
        travel_time=travel_time,
        user_type=user_type,
    )
    cached = _get_cached(cache_key)
    if cached:
        return cached

    comparisons: list[dict[str, Any]] = []
    selected_result = None

    for mode in ("fastest", "safest", "balanced"):
        result = _run_route(
            segments=adjusted_segments,
            origin=origin,
            destination=destination,
            mode=mode,
        )
        if result is None:
            return None

        comparison_item = {
            "mode": mode,
            "eta_minutes": result["eta_minutes"],
            "total_distance_km": result["total_distance_km"],
            "route_score": result["route_score"],
            "path": result["path"],
        }
        comparisons.append(comparison_item)

        if mode == selected_mode:
            selected_result = result

    if selected_result is None:
        return None

    explanation = generate_explanation(
        selected_mode=selected_mode,
        selected_result=selected_result,
        comparisons=comparisons,
        alerts=alerts,
        travel_time=travel_time,
        user_type=user_type,
    )

    response = {
        "origin": origin,
        "destination": destination,
        "mode": selected_mode,
        "travel_time": travel_time,
        "user_type": user_type,
        "eta_minutes": selected_result["eta_minutes"],
        "total_distance_km": selected_result["total_distance_km"],
        "route_score": selected_result["route_score"],
        "path": selected_result["path"],
        "segments": selected_result["segments"],
        "alerts": alerts,
        "cache_hit": False,
        "explanation": explanation,
        "comparisons": comparisons,
    }

    _set_cached(cache_key, response)
    return response