import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import os  # noqa: E402
import subprocess  # noqa: E402

import pytest  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def client(tmp_path_factory):
    if not (ROOT / "db" / "seed.sqlite").exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "build.py")], check=True)
    os.environ["DB_LIVE_PATH"] = str(tmp_path_factory.mktemp("db") / "live.sqlite")
    os.environ["MEDIA_DIR"] = str(tmp_path_factory.mktemp("media"))
    for k in ("GEMINI_API_KEY", "GROQ_API_KEY"):
        os.environ[k] = ""
    os.environ["STREAM_RATE_LIMIT"] = "100/minute"
    os.environ["UPLOAD_RATE_LIMIT"] = "100/minute"
    os.environ["RULE_TEST_RATE_LIMIT"] = "100/minute"
    os.environ["LIVE_RATE_LIMIT"] = "100/minute"
    from fastapi.testclient import TestClient

    from api.main import app
    return TestClient(app)


