"""env.example must load cleanly, because the source compose mounts the checkout (and .env) into
/app and Settings reads .env with extra keys forbidden. An undeclared key there crashes startup."""
from pathlib import Path

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[1]


def _keys(path: Path) -> set[str]:
    keys = set()
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            keys.add(line.split("=", 1)[0].strip())
    return keys


def test_env_example_loads_into_settings():
    settings = Settings(_env_file=ROOT / "env.example")
    assert settings.PAR_BIND_ADDRESS == "127.0.0.1"


def test_every_env_example_key_is_a_declared_setting():
    undeclared = {key for key in _keys(ROOT / "env.example") if key not in Settings.model_fields}
    assert not undeclared, f"Declare these in Settings or startup fails: {sorted(undeclared)}"
