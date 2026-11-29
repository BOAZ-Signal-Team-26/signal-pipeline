import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "db") not in sys.path:
    sys.path.insert(0, str(ROOT / "db"))

from verify_schema_ddl import verify_schema_ddl


def test_ddl_tables_match_dbml() -> None:
    sql = (ROOT / "db/migrations/V1__erd_v2_2.sql").read_text(encoding="utf-8")
    report = verify_schema_ddl()
    assert report.dbml_tables == 17
    assert report.sql_tables == 17
    assert report.schema_counts == {"raw": 5, "staging": 9, "mart": 3}
    assert report.total_columns == 236
    assert report.total_not_null == 127
    assert report.dbml_enums == 27
    assert report.checked_enum_columns == 30
    assert report.unprefixed_tables == []
    assert report.table_diffs == []
    assert report.column_diffs == []
    assert report.not_null_diffs == []
    assert report.enum_diffs == []
    assert report.total_mismatches == 0
    assert not re.search(r"^create table if not exists \w+ \(", sql, re.MULTILINE)
