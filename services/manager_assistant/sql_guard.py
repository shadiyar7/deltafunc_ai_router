"""Safety guard ensuring LLM-generated SQL is strictly read-only and allowlisted."""

from __future__ import annotations

import re

ALLOWED_TABLES: frozenset[str] = frozenset({"offer_analysis"})

_FORBIDDEN_KEYWORDS_RE = re.compile(
    r"\b("
    r"INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|EXEC|EXECUTE|"
    r"COPY|CALL|MERGE|DO|SET|VACUUM|REINDEX|ATTACH|DETACH|PRAGMA|INTO\s+OUTFILE"
    r")\b",
    re.IGNORECASE,
)
_TABLE_REF_RE = re.compile(r"\b(?:FROM|JOIN)\s+([a-zA-Z_][a-zA-Z0-9_.]*)", re.IGNORECASE)
_CTE_NAME_RE = re.compile(r"\b(?:WITH|,)\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+AS\s*\(", re.IGNORECASE)
_LIMIT_RE = re.compile(r"\bLIMIT\s+(\d+)\b", re.IGNORECASE)


class SQLValidationError(ValueError):
    """Raised when an LLM-generated SQL statement violates read-only safety rules."""


def _strip_code_fences(sql: str) -> str:
    cleaned = sql.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:sql)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def validate_readonly_sql(
    sql: str,
    *,
    allowed_tables: frozenset[str] = ALLOWED_TABLES,
    max_limit: int = 100,
) -> str:
    """Validate and normalize an LLM-generated SQL query for safe read-only execution."""
    cleaned = _strip_code_fences(sql)
    if not cleaned:
        raise SQLValidationError("SQL query is empty.")

    # Reject inline or block SQL comments used to obscure malicious fragments.
    if "--" in cleaned or "/*" in cleaned or "*/" in cleaned:
        raise SQLValidationError("SQL comments are not permitted.")

    # Allow at most a single trailing semicolon; block stacked statements.
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()
    if ";" in cleaned:
        raise SQLValidationError("Multiple SQL statements are not permitted.")

    if not re.match(r"^(?:SELECT|WITH)\b", cleaned, flags=re.IGNORECASE):
        raise SQLValidationError("Only SELECT or WITH read-only queries are allowed.")

    forbidden_match = _FORBIDDEN_KEYWORDS_RE.search(cleaned)
    if forbidden_match:
        raise SQLValidationError(
            f"Forbidden SQL keyword detected: {forbidden_match.group(1).upper()}"
        )

    cte_names = {m.group(1).lower() for m in _CTE_NAME_RE.finditer(cleaned)}
    # Remove single-quoted string literals before checking table references.
    without_strings = re.sub(r"'(?:''|[^'])*'", "''", cleaned)
    referenced_tables = {
        m.group(1).split(".")[-1].lower() for m in _TABLE_REF_RE.finditer(without_strings)
    }
    disallowed = referenced_tables - allowed_tables - cte_names
    if not referenced_tables:
        raise SQLValidationError("Query must reference an allowlisted table.")
    if disallowed:
        bad = ", ".join(sorted(disallowed))
        raise SQLValidationError(f"Query references disallowed table(s): {bad}")

    limit_match = _LIMIT_RE.search(cleaned)
    if limit_match is None:
        cleaned = f"{cleaned} LIMIT {max_limit}"
    else:
        existing_limit = int(limit_match.group(1))
        if existing_limit > max_limit:
            cleaned = _LIMIT_RE.sub(f"LIMIT {max_limit}", cleaned, count=1)

    return cleaned
