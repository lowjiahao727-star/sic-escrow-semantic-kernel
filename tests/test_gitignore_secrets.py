"""P0.2: local secret files must be ignored; .env.example preserved."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _ignored(name: str) -> bool:
    return subprocess.run(["git", "check-ignore", "-q", name], cwd=ROOT,
                          capture_output=True, check=False).returncode == 0


def test_secret_files_ignored():
    for name in (".env", ".env.local", "secrets.json", "private.key", "id_rsa"):
        assert _ignored(name), f"{name} is not gitignored"


def test_env_example_preserved():
    assert not _ignored(".env.example")
    assert (ROOT / ".env.example").is_file()
