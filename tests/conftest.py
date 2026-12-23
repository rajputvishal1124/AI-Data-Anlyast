import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from database import DuckDatabase, load_file  # noqa: E402


@pytest.fixture(scope="session")
def shop(tmp_path_factory):
    """The real retail data, loaded and locked the same way the app does it."""
    path = tmp_path_factory.mktemp("db") / "shop.duckdb"
    load_file(ROOT / "data" / "online_retail.parquet", path, "sales")
    return DuckDatabase(path)
