import logging
import os
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.db import (
    fetch_alerts_by_location,
    fetch_alerts_for_locations,
    fetch_snapshot,
    init_db,
    ping_database,
    validate_location_dataset,
)
from app.models import RouteRequest, RouteResponse
from app.services.route_engine import (
    analyze_route_bundle,
    build_graph,
    graph_has_any_route,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "app", "static")
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)

logger = logging.getLogger("movesmart_app")
logger.setLevel(logging.INFO)

if not logger.handlers:
    handler = RotatingFileHandler(
        os.path.join(LOG_DIR, "app.log"),
        maxBytes=1_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    )
    logger.addHandler(handler)


def resolve_location_name(raw_name: str, available_locations: list[str]) -> str | None:
    normalized = " ".join(raw_name.strip().split())
    mapping = {name.casefold(): name for name in available_locations}
    return mapping.get(normalized.casefold())


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db()

        db_ok, reason = ping_database()
        if not db_ok:
            raise RuntimeError(f"Startup validation failed: {reason}")

        snapshot = fetch_snapshot()
        validate_location_dataset(snapshot["locations"])

        graph = build_graph(snapshot["segments"])
        if not graph_has_any_route(graph):
            raise RuntimeError("Startup validation failed: no solvable route exists")

        logger.info("Application startup complete. Database and routing validation passed.")
        yield
        logger.info("Application shutdown complete.")

    app = FastAPI(
        title="MOVESMART",
        version="10.0.0",
        lifespan=lifespan,
    )

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        logger.warning("Validation error on %s: %s", request.url.path, exc.errors())
        return JSONResponse(
            status_code=422,
            content={"error": "Validation failed", "details": exc.errors()},
        )

    @app.exception_handler(Exception)
    async def generic_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled error on %s: %s", request.url.path, str(exc))
        return JSONResponse(
            status_code=500,
            content={"error": "Internal server error"},
        )

    @app.get("/")
    def serve_home():
        return FileResponse(os.path.join(STATIC_DIR, "index.html"))

    @app.get("/api/health")
    def health():
        db_ok, reason = ping_database()
        status_code = 200 if db_ok else 503
        return JSONResponse(
            status_code=status_code,
            content={
                "status": "ok" if db_ok else "degraded",
                "service": "movesmart",
                "database": reason,
            },
        )

    @app.get("/api/locations")
    def get_locations():
        snapshot = fetch_snapshot()
        validate_location_dataset(snapshot["locations"])
        return {"locations": snapshot["locations"]}

    @app.get("/api/alerts/{location}")
    def get_alerts(location: str):
        snapshot = fetch_snapshot()
        validate_location_dataset(snapshot["locations"])

        resolved = resolve_location_name(location, snapshot["locations"])
        if not resolved:
            raise HTTPException(status_code=404, detail="Location not found")

        return {
            "location": resolved,
            "alerts": fetch_alerts_by_location(resolved),
        }

    @app.post("/api/route", response_model=RouteResponse)
    def get_route(payload: RouteRequest):
        snapshot = fetch_snapshot()
        validate_location_dataset(snapshot["locations"])

        origin = resolve_location_name(payload.origin, snapshot["locations"])
        destination = resolve_location_name(payload.destination, snapshot["locations"])

        if not origin:
            raise HTTPException(status_code=404, detail=f"Unknown origin: {payload.origin}")
        if not destination:
            raise HTTPException(status_code=404, detail=f"Unknown destination: {payload.destination}")

        initial_alerts = fetch_alerts_for_locations([origin, destination])

        try:
            result = analyze_route_bundle(
                base_segments=snapshot["segments"],
                origin=origin,
                destination=destination,
                selected_mode=payload.mode,
                graph_signature=snapshot["graph_signature"],
                travel_time=payload.travel_time,
                user_type=payload.user_type,
                alerts=initial_alerts,
            )
        except ValueError as exc:
            logger.error("Invalid route dataset: %s", str(exc))
            raise HTTPException(status_code=500, detail=f"Invalid route dataset: {exc}") from exc

        if result is None:
            raise HTTPException(
                status_code=404,
                detail="No route found between the selected locations",
            )

        route_alerts = fetch_alerts_for_locations(result["path"])
        result["alerts"] = route_alerts

        logger.info(
            "Route computed | origin=%s | destination=%s | mode=%s | travel_time=%s | user_type=%s | eta=%s | cache_hit=%s",
            origin,
            destination,
            payload.mode,
            payload.travel_time,
            payload.user_type,
            result["eta_minutes"],
            result["cache_hit"],
        )

        return result

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("app.main:app", host=host, port=port, reload=False)