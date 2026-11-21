import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.fernet import Fernet  # noqa: E402
import pytest  # noqa: E402

from app.config import Config  # noqa: E402


@pytest.fixture
def config(tmp_path) -> Config:
    return Config(
        bot_token="test-token",
        encryption_key=Fernet.generate_key(),
        default_tz="Europe/Moscow",
        store_password=False,
        admin_id=None,
        application_key="test-app-key",
        db_path=tmp_path / "bot.db",
    )
