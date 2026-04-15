import os
import sqlite3
import tempfile
import unittest

from fastapi.testclient import TestClient


class MobilityApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.db_path = os.path.join(cls.temp_dir.name, "mobility_test.db")
        os.environ["MOBILITY_DB_PATH"] = cls.db_path

        from app.main import create_app
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("MOBILITY_DB_PATH", None)
        cls.temp_dir.cleanup()

    def test_health(self):
        with TestClient(self.app) as client:
            response = client.get("/api/health")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["status"], "ok")

    def test_locations(self):
        with TestClient(self.app) as client:
            response = client.get("/api/locations")
            self.assertEqual(response.status_code, 200)
            self.assertGreaterEqual(len(response.json()["locations"]), 2)

    def test_valid_route_contains_explanation_and_comparisons(self):
        with TestClient(self.app) as client:
            response = client.post("/api/route", json={
                "origin": "Metro Station",
                "destination": "Airport",
                "mode": "balanced",
                "travel_time": "night",
                "user_type": "solo_traveler"
            })
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertGreater(payload["eta_minutes"], 0)
            self.assertGreater(len(payload["segments"]), 0)
            self.assertGreaterEqual(len(payload["explanation"]), 2)
            self.assertEqual(len(payload["comparisons"]), 3)

    def test_case_insensitive_route(self):
        with TestClient(self.app) as client:
            response = client.post("/api/route", json={
                "origin": "metro station",
                "destination": "airport",
                "mode": "fastest",
                "travel_time": "morning_peak",
                "user_type": "office_commuter"
            })
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertEqual(payload["origin"], "Metro Station")
            self.assertEqual(payload["destination"], "Airport")

    def test_same_origin_destination(self):
        with TestClient(self.app) as client:
            response = client.post("/api/route", json={
                "origin": "Airport",
                "destination": "airport",
                "mode": "balanced",
                "travel_time": "afternoon",
                "user_type": "student"
            })
            self.assertEqual(response.status_code, 422)

    def test_invalid_mode(self):
        with TestClient(self.app) as client:
            response = client.post("/api/route", json={
                "origin": "Airport",
                "destination": "Tech Park",
                "mode": "cheapest",
                "travel_time": "afternoon",
                "user_type": "student"
            })
            self.assertEqual(response.status_code, 422)

    def test_invalid_travel_time(self):
        with TestClient(self.app) as client:
            response = client.post("/api/route", json={
                "origin": "Airport",
                "destination": "Tech Park",
                "mode": "balanced",
                "travel_time": "midnight_chaos",
                "user_type": "student"
            })
            self.assertEqual(response.status_code, 422)

    def test_invalid_user_type(self):
        with TestClient(self.app) as client:
            response = client.post("/api/route", json={
                "origin": "Airport",
                "destination": "Tech Park",
                "mode": "balanced",
                "travel_time": "afternoon",
                "user_type": "vip"
            })
            self.assertEqual(response.status_code, 422)

    def test_unknown_location(self):
        with TestClient(self.app) as client:
            response = client.post("/api/route", json={
                "origin": "Moon Base",
                "destination": "Airport",
                "mode": "balanced",
                "travel_time": "afternoon",
                "user_type": "solo_traveler"
            })
            self.assertEqual(response.status_code, 404)

    def test_alerts_endpoint(self):
        with TestClient(self.app) as client:
            response = client.get("/api/alerts/River Bridge")
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertEqual(payload["location"], "River Bridge")
            self.assertIsInstance(payload["alerts"], list)

    def test_cache_hit_on_repeat(self):
        with TestClient(self.app) as client:
            first = client.post("/api/route", json={
                "origin": "Metro Station",
                "destination": "Airport",
                "mode": "balanced",
                "travel_time": "night",
                "user_type": "solo_traveler"
            })
            second = client.post("/api/route", json={
                "origin": "Metro Station",
                "destination": "Airport",
                "mode": "balanced",
                "travel_time": "night",
                "user_type": "solo_traveler"
            })
            self.assertEqual(first.status_code, 200)
            self.assertEqual(second.status_code, 200)
            self.assertFalse(first.json()["cache_hit"])
            self.assertTrue(second.json()["cache_hit"])

    def test_legacy_migration(self):
        legacy_db = os.path.join(self.temp_dir.name, "legacy.db")
        os.environ["MOBILITY_DB_PATH"] = legacy_db

        conn = sqlite3.connect(legacy_db)
        cur = conn.cursor()
        cur.execute("CREATE TABLE locations (name TEXT PRIMARY KEY)")
        cur.execute("""
            CREATE TABLE segments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                start TEXT,
                end TEXT,
                distance REAL,
                congestion REAL,
                safety REAL
            )
        """)
        cur.execute("""
            CREATE TABLE alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                location TEXT,
                message TEXT
            )
        """)
        cur.execute("INSERT INTO locations(name) VALUES ('Airport')")
        cur.execute("INSERT INTO locations(name) VALUES ('Tech Park')")
        cur.execute("""
            INSERT INTO segments(start, end, distance, congestion, safety)
            VALUES ('Airport', 'Tech Park', 3.0, 1.1, 0.9)
        """)
        cur.execute("""
            INSERT INTO alerts(location, message)
            VALUES ('Airport', 'Legacy alert')
        """)
        conn.commit()
        conn.close()

        from app.main import create_app
        legacy_app = create_app()

        with TestClient(legacy_app) as client:
            health = client.get("/api/health")
            self.assertEqual(health.status_code, 200)

            route = client.post("/api/route", json={
                "origin": "Airport",
                "destination": "Tech Park",
                "mode": "balanced",
                "travel_time": "afternoon",
                "user_type": "student"
            })
            self.assertEqual(route.status_code, 200)

        os.environ["MOBILITY_DB_PATH"] = self.db_path


if __name__ == "__main__":
    unittest.main()