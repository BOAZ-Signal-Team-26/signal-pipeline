import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "db") not in sys.path:
    sys.path.insert(0, str(ROOT / "db"))

from verify_schema_ddl import _parse_sql_tables, verify_schema_ddl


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


def test_parse_sql_ignores_block_comments_and_marks_table_level_pk() -> None:
    sample = """
/*
create table fake_in_comment (
  id int
);
*/
create table if not exists raw.sample_pk (
  a bigint,
  b text,
  c text,
  primary key (a, b)
);
create table if not exists raw.sample_chk (
  c text,
  constraint c_check check (c <> 'primary key (c)')
);
"""
    tables, _, counts, unprefixed = _parse_sql_tables(sample)
    assert unprefixed == []
    assert counts == {"raw": 2, "staging": 0, "mart": 0}
    assert tables == {
        "sample_pk": {"a": True, "b": True, "c": False},
        "sample_chk": {"c": False},
    }


def test_table_outside_allowed_schemas_is_reported(tmp_path: Path) -> None:
    sql = (ROOT / "db/migrations/V1__erd_v2_2.sql").read_text(encoding="utf-8")
    extra = tmp_path / "extra.sql"
    extra.write_text(
        sql + "\ncreate table public.extra (\n  id int\n);\n", encoding="utf-8"
    )
    report = verify_schema_ddl(sql_path=extra)
    assert report.schema_counts["public"] == 1
    assert report.table_diffs == [
        "DDL에만 있는 표: extra",
        "허용되지 않은 스키마: public",
    ]
    assert report.total_mismatches > 0
