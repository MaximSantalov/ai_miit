import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PROCEDURES = ROOT / "data" / "procedures"
SCHEMA = ROOT / "data" / "schema.sql"
