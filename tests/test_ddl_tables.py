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
    tables, _, counts, unprefixed, _, unparsed = _parse_sql_tables(sample)
    assert unparsed == 0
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


def _variant(tmp_path: Path, old: str, new: str) -> Path:
    sql = (ROOT / "db/migrations/V1__erd_v2_2.sql").read_text(encoding="utf-8")
    assert sql.count(old) == 1
    out = tmp_path / "variant.sql"
    out.write_text(sql.replace(old, new), encoding="utf-8")
    return out


def test_one_line_create_table_is_reported(tmp_path: Path) -> None:
    # Codex 리뷰(PR #113): 한 줄 선언 표가 검증에서 빠지던 문제
    sql = (ROOT / "db/migrations/V1__erd_v2_2.sql").read_text(encoding="utf-8")
    extra = tmp_path / "one_line.sql"
    extra.write_text(sql + "\nCREATE TABLE public.extra (id int);\n", encoding="utf-8")
    report = verify_schema_ddl(sql_path=extra)
    assert "해석하지 못한 CREATE TABLE: 1건" in report.table_diffs


def test_swapped_schema_is_reported(tmp_path: Path) -> None:
    # Codex 리뷰(PR #113): 스키마별 표 수가 같아도 표 위치가 바뀌면 불일치
    path = _variant(
        tmp_path,
        "create table if not exists raw.document (",
        "create table if not exists staging.document (",
    )
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "create table if not exists staging.distributor (",
            "create table if not exists raw.distributor (",
        ),
        encoding="utf-8",
    )
    report = verify_schema_ddl(sql_path=path)
    assert report.schema_counts == {"raw": 5, "staging": 9, "mart": 3}
    assert "document 스키마: 기대 raw, DDL staging" in report.table_diffs
    assert "distributor 스키마: 기대 staging, DDL raw" in report.table_diffs


def test_enum_check_with_or_is_reported(tmp_path: Path) -> None:
    # Codex 리뷰(PR #113): CHECK에 OR로 값을 더하면 허용값을 확정할 수 없음
    path = _variant(
        tmp_path,
        "check (run_kind in ('EXTRACT', 'SCORE'))",
        "check (run_kind in ('EXTRACT', 'SCORE') or run_kind = 'OTHER')",
    )
    report = verify_schema_ddl(sql_path=path)
    assert any(d.startswith("pipeline_run.run_kind") for d in report.enum_diffs)
