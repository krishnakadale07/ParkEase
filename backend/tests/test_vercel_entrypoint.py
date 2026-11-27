import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class VercelEntrypointTestCase(unittest.TestCase):
    def test_api_index_boots_in_vercel_environment_without_env_file(self):
        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))

        temp_db = Path(tempfile.gettempdir()) / "parkease.db"
        if temp_db.exists():
            temp_db.unlink()

        from app import create_app
        from app.config import Config

        with (
            patch.object(Config, "SECRET_KEY", None),
            patch.object(Config, "JWT_SECRET_KEY", None),
            patch.dict(
                os.environ,
                {
                    "VERCEL": "1",
                    "VERCEL_DEPLOYMENT_ID": "test-deploy-001",
                    "SECRET_KEY": "",
                    "JWT_SECRET_KEY": "",
                    "DATABASE_URL": "",
                    "DB_HOST": "",
                },
                clear=False,
            ),
        ):
            vercel_app = create_app()
            vercel_app.config["TESTING"] = True
            client = vercel_app.test_client()

            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.get("/parking").status_code, 200)
            self.assertEqual(client.get("/book").status_code, 200)
            self.assertEqual(client.get("/payments").status_code, 200)
            self.assertEqual(client.get("/admin").status_code, 200)

            health = client.get("/api/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.json, {"status": "ok", "database": "ok"})

            self.assertEqual(len(client.get("/api/parking").json), 4)
            self.assertEqual(len(client.get("/api/payment/rates").json), 3)

            with vercel_app.app_context():
                from app.extensions import db

                db.session.remove()
                db.engine.dispose()

        if temp_db.exists():
            temp_db.unlink()

        import api.index as entry

        self.assertIsNotNone(entry.app)


if __name__ == "__main__":
    unittest.main()
