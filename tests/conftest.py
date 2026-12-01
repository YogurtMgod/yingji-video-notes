import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from backend import storage


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, 'DATA', tmp_path / 'data')
    storage.initialize()
    return storage.DATA
