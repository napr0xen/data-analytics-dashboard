import subprocess
import sys
from pathlib import Path

import pytest

from datalens.ingest import ingest
from datalens.store import Workspace

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def sample_csv() -> Path:
    path = ROOT / "examples" / "sales.csv"
    if not path.exists():
        subprocess.run([sys.executable, str(ROOT / "examples" / "make_sample.py")], check=True)
    return path


@pytest.fixture
def workspace(tmp_path) -> Workspace:
    return Workspace(tmp_path / "ws")


@pytest.fixture
def sales(workspace, sample_csv) -> Workspace:
    ingest(workspace, sample_csv, "sales.csv")
    return workspace
