"""docs/schema.dbml과 물리 DDL(db/migrations/*.sql)의 불일치 0건을 검증한다.

실행 예:
    uv run python db/verify_schema_ddl.py
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DBML = ROOT / "docs" / "schema.dbml"
DEFAULT_SQL = ROOT / "db" / "migrations" / "V1__erd_v2_2.sql"
# 표별 스키마 배치. DBML에는 스키마가 없으므로 signal-infra docs/storage-design.md 3.6절 표를 옮겨 둠
# (data-model.md 「물리 결정」 6: raw 5, staging 9, mart 3)
EXPECTED_SCHEMA = {
    **dict.fromkeys(
        (
            "pipeline_run",
            "collection_attempt",
            "raw_object",
            "document",
            "source_watermark",
        ),
        "raw",
    ),
    **dict.fromkeys(
        (
            "distributor",
            "fund_group",
            "product",
            "product_distributor",
            "document_product",
            "match_failure",
            "file_extraction",
            "section",
            "llm_field_extraction",
        ),
        "staging",
    ),
    **dict.fromkeys(("metric_definition", "population_snapshot", "score"), "mart"),
}


@dataclass(frozen=True)
class SchemaSyncReport:
    """DBML과 물리 DDL의 대조 결과."""

    dbml_tables: int
    sql_tables: int
    schema_counts: dict[str, int]
    total_columns: int
    total_not_null: int
    dbml_enums: int
    checked_enum_columns: int
    unprefixed_tables: list[str]
    table_diffs: list[str]
    column_diffs: list[str]
    not_null_diffs: list[str]
    enum_diffs: list[str]

    @property
    def total_mismatches(self) -> int:
        return (
            len(self.unprefixed_tables)
            + len(self.table_diffs)
            + len(self.column_diffs)
            + len(self.not_null_diffs)
            + len(self.enum_diffs)
        )


def _parse_dbml_enums(dbml: str) -> dict[str, list[str]]:
    enums: dict[str, list[str]] = {}
    for match in re.finditer(
        r"^Enum (\w+) \{\n(.*?)\n\}", dbml, re.MULTILINE | re.DOTALL
    ):
        name = match.group(1)
        vals: list[str] = []
        for line in match.group(2).splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("//"):
                continue
            val = re.sub(r"\s*\[.*$", "", stripped).strip()
            if (val.startswith('"') and val.endswith('"')) or (
                val.startswith("'") and val.endswith("'")
            ):
                val = val[1:-1]
            vals.append(val)
        enums[name] = vals
    return enums


def _parse_dbml_tables(dbml: str) -> dict[str, dict[str, tuple[str, bool]]]:
    tables: dict[str, dict[str, tuple[str, bool]]] = {}
    for match in re.finditer(
        r"^Table (\w+) \{\n(.*?)\n\}", dbml, re.MULTILINE | re.DOTALL
    ):
        tname = match.group(1)
        cols: dict[str, tuple[str, bool]] = {}
        in_block = False
        for line in match.group(2).splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("//"):
                continue
            if stripped.startswith(("indexes {", "Note:")):
                in_block = True
                continue
            if in_block:
                if stripped == "}":
                    in_block = False
                continue
            col_match = re.match(r"^(\w+)\s+([^\s\[]+)(.*)$", stripped)
            if col_match:
                cname, ctype, rest = (
                    col_match.group(1),
                    col_match.group(2),
                    col_match.group(3),
                )
                not_null = ("not null" in rest) or ("pk" in rest)
                cols[cname] = (ctype, not_null)
        tables[tname] = cols
    return tables


def _check_body(text: str) -> str | None:
    """첫 「check (」부터 짝이 맞는 닫는 괄호까지의 안쪽 식. check가 없으면 None."""
    m = re.search(r"\bcheck\s*\(", text, re.IGNORECASE)
    if not m:
        return None
    depth, start = 1, m.end()
    for i in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        if depth == 0:
            return text[start:i]
    return text[start:]


def _parse_sql_tables(
    sql: str,
) -> tuple[
    dict[str, dict[str, bool]],
    dict[tuple[str, str], list[str] | None],
    dict[str, int],
    list[str],
    dict[str, str],
    int,
]:
    """반환: 표별 칼럼 NOT NULL, enum CHECK 값(식이 「칼럼 in (…)」 하나가 아니면 None), 스키마별 표 수,
    스키마 없는 표, 표별 스키마, 해석하지 못한 CREATE TABLE 수."""
    tables: dict[str, dict[str, bool]] = {}
    table_schema: dict[str, str] = {}
    checks: dict[tuple[str, str], list[str] | None] = {}
    schema_counts = {"raw": 0, "staging": 0, "mart": 0}

    # 블록 주석(/* ... */) 안의 예시 CREATE TABLE 오탐 방지
    sql_no_block = re.sub(r"/\*.*?\*/", "", sql, flags=re.DOTALL)

    unprefixed = re.findall(
        r"^create table(?: if not exists)? (\w+) \(",
        sql_no_block,
        re.MULTILINE | re.IGNORECASE,
    )

    declared = len(
        re.findall(r"^\s*create\s+table\b", sql_no_block, re.MULTILINE | re.IGNORECASE)
    )
    pattern = re.compile(
        # 허용 목록 밖 스키마(public 등)도 수집해 DBML 대조와 스키마 점검에 넣는다
        r"^create table(?: if not exists)? (\w+)\.(\w+) \(\n(.*?)\n\);",
        re.MULTILINE | re.DOTALL | re.IGNORECASE,
    )
    table_check_re = re.compile(
        r"check\s*\(\s*(\w+)\s+in\s*\(([^)]+)\)",
        re.IGNORECASE,
    )
    table_pk_re = re.compile(
        # 줄 맨 앞(선택적 CONSTRAINT 이름 뒤)의 PRIMARY KEY만. CHECK 문자열 안의 글자는 무시
        r"(?:constraint\s+\w+\s+)?primary\s+key\s*\(([^)]+)\)",
        re.IGNORECASE,
    )
    for match in pattern.finditer(sql_no_block):
        schema, tname, body = match.group(1).lower(), match.group(2), match.group(3)
        schema_counts[schema] = schema_counts.get(schema, 0) + 1
        table_schema[tname] = schema
        cols: dict[str, bool] = {}
        pk_cols: set[str] = set()
        for raw_line in body.splitlines():
            line = re.sub(r"--.*$", "", raw_line).strip()
            if not line:
                continue
            low = line.lower()
            if low.startswith(
                ("constraint ", "primary key", "unique ", "check ", "foreign key")
            ):
                tbl_chk = table_check_re.search(line)
                if tbl_chk:
                    cname_chk = tbl_chk.group(1)
                    checks[(tname, cname_chk)] = [
                        v.strip().strip("'") for v in tbl_chk.group(2).split(",")
                    ]
                tbl_pk = table_pk_re.match(line)
                if tbl_pk:
                    for col_part in tbl_pk.group(1).split(","):
                        col_clean = col_part.strip().strip('"')
                        if col_clean:
                            pk_cols.add(col_clean)
                continue
            col_match = re.match(r"^(\w+)\s+(.*)$", line)
            if col_match:
                cname, rest = col_match.group(1), col_match.group(2)
                not_null = ("not null" in rest.lower()) or (
                    "primary key" in rest.lower()
                )
                cols[cname] = not_null
                body_chk = _check_body(rest)
                if body_chk is not None:
                    # 「칼럼 in (…)」 하나만 허용. OR 등이 붙으면 허용값을 확정할 수 없으므로 None
                    chk = re.fullmatch(
                        r"\s*" + re.escape(cname) + r"\s+in\s*\(([^)]+)\)\s*",
                        body_chk,
                        re.IGNORECASE,
                    )
                    checks[(tname, cname)] = (
                        [v.strip().strip("'") for v in chk.group(1).split(",")]
                        if chk
                        else None
                    )
        for pk_col in pk_cols:
            if pk_col in cols:
                cols[pk_col] = True
        tables[tname] = cols
    unparsed = declared - len(tables) - len(unprefixed)
    return tables, checks, schema_counts, unprefixed, table_schema, unparsed


def verify_schema_ddl(
    dbml_path: Path = DEFAULT_DBML,
    sql_path: Path = DEFAULT_SQL,
) -> SchemaSyncReport:
    """DBML과 DDL의 표·칼럼·NOT NULL·enum CHECK·스키마 접두어 일치 여부를 전수 대조한다."""
    dbml = dbml_path.read_text(encoding="utf-8")
    sql = sql_path.read_text(encoding="utf-8")

    dbml_enums = _parse_dbml_enums(dbml)
    dbml_tables = _parse_dbml_tables(dbml)
    sql_tables, sql_checks, schema_counts, unprefixed, table_schema, unparsed = (
        _parse_sql_tables(sql)
    )

    table_diffs: list[str] = []
    only_dbml = sorted(set(dbml_tables) - set(sql_tables))
    only_sql = sorted(set(sql_tables) - set(dbml_tables))
    if only_dbml:
        table_diffs.append(f"DBML에만 있는 표: {', '.join(only_dbml)}")
    if only_sql:
        table_diffs.append(f"DDL에만 있는 표: {', '.join(only_sql)}")
    if extra := sorted(set(schema_counts) - {"raw", "staging", "mart"}):
        table_diffs.append(f"허용되지 않은 스키마: {', '.join(extra)}")
    if unparsed:
        table_diffs.append(f"해석하지 못한 CREATE TABLE: {unparsed}건")
    for tname, schema in sorted(table_schema.items()):
        expected = EXPECTED_SCHEMA.get(tname)
        if expected and expected != schema:
            table_diffs.append(f"{tname} 스키마: 기대 {expected}, DDL {schema}")

    column_diffs: list[str] = []
    not_null_diffs: list[str] = []
    enum_diffs: list[str] = []
    checked_enum_columns = 0

    for tname in sorted(set(dbml_tables) & set(sql_tables)):
        d_cols = dbml_tables[tname]
        s_cols = sql_tables[tname]
        miss_in_sql = sorted(set(d_cols) - set(s_cols))
        miss_in_dbml = sorted(set(s_cols) - set(d_cols))
        if miss_in_sql:
            column_diffs.append(f"{tname} DDL 누락 칼럼: {', '.join(miss_in_sql)}")
        if miss_in_dbml:
            column_diffs.append(f"{tname} DBML 누락 칼럼: {', '.join(miss_in_dbml)}")

        for cname in sorted(set(d_cols) & set(s_cols)):
            ctype, d_nn = d_cols[cname]
            s_nn = s_cols[cname]
            if d_nn != s_nn:
                not_null_diffs.append(f"{tname}.{cname}: DBML={d_nn}, DDL={s_nn}")
            if ctype in dbml_enums:
                checked_enum_columns += 1
                d_vals = set(dbml_enums[ctype])
                if sql_checks.get((tname, cname), []) is None:
                    enum_diffs.append(
                        f"{tname}.{cname}({ctype}): CHECK가 「in (…)」 하나가 아니라 허용값을 확정할 수 없음"
                    )
                    continue
                s_vals = set(sql_checks.get((tname, cname), []))
                if d_vals != s_vals:
                    only_d = sorted(d_vals - s_vals)
                    only_s = sorted(s_vals - d_vals)
                    enum_diffs.append(
                        f"{tname}.{cname}({ctype}): DBML만={only_d}, DDL만={only_s}"
                    )

    total_columns = sum(len(v) for v in dbml_tables.values())
    total_not_null = sum(
        1 for v in dbml_tables.values() for _, (_, nn) in v.items() if nn
    )
    return SchemaSyncReport(
        dbml_tables=len(dbml_tables),
        sql_tables=len(sql_tables),
        schema_counts=schema_counts,
        total_columns=total_columns,
        total_not_null=total_not_null,
        dbml_enums=len(dbml_enums),
        checked_enum_columns=checked_enum_columns,
        unprefixed_tables=unprefixed,
        table_diffs=table_diffs,
        column_diffs=column_diffs,
        not_null_diffs=not_null_diffs,
        enum_diffs=enum_diffs,
    )


def main() -> None:
    report = verify_schema_ddl()
    payload = asdict(report)
    payload["total_mismatches"] = report.total_mismatches
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if report.total_mismatches > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
