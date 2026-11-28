import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from citewarden.config import load_config  # noqa: E402


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A throwaway Citewarden project: real config, recorded HTTP fixtures, mock model, offline."""
    for var in ("GEMINI_API_KEY", "GROQ_API_KEY", "KEENABLE_API_KEY", "OWNER_EMAIL", "SMTP_HOST"):
        monkeypatch.setenv(var, "")
    shutil.copy(ROOT / "citewarden.toml", tmp_path / "citewarden.toml")
    (tmp_path / "fixtures").mkdir()
    shutil.copytree(ROOT / "fixtures" / "http", tmp_path / "fixtures" / "http")
    cfg = load_config(tmp_path)
    cfg.force_mock = True
    cfg.offline = True
    cfg.ensure_dirs()
    return cfg


TRAPS = ROOT / "tests" / "trap_pack" / "inputs"
