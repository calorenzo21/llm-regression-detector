"""Run history on SQLite: every stored Run with its case results."""

import sqlite3
from pathlib import Path

from ..domain.models import EvalRun, RunSummary

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id              TEXT PRIMARY KEY,   -- UUID como texto
    timestamp       TEXT NOT NULL,      -- ISO 8601 en UTC (ordena cronológicamente como texto)
    model           TEXT NOT NULL,
    prompt_version  INTEGER NOT NULL,   -- versión declarada (legible)
    prompt_hash     TEXT NOT NULL,      -- hash del contenido (no puede mentir)
    dataset_version TEXT NOT NULL,      -- hash del dataset
    judge_model     TEXT                -- NULL si el run corrió sin judge
);

CREATE TABLE IF NOT EXISTS case_results (
    run_id             TEXT    NOT NULL,
    case_id            TEXT    NOT NULL,
    expected_category  TEXT    NOT NULL,
    predicted_category TEXT    NOT NULL,
    expected_summary   TEXT    NOT NULL,
    predicted_summary  TEXT    NOT NULL,
    success            INTEGER NOT NULL,   -- 0/1: SQLite no tiene BOOLEAN
    difficulty         TEXT    NOT NULL,
    latency_ms         REAL,
    input_tokens       INTEGER,
    output_tokens      INTEGER,
    summary_score      INTEGER,            -- 1-5 del judge; NULL si no se juzgó

    PRIMARY KEY (run_id, case_id),
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
);
"""


def connect(db_path: str) -> sqlite3.Connection:
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def save_run(run: EvalRun, conn: sqlite3.Connection) -> None:
    """Guarda un run completo (metadata + resultados) en UNA transacción."""
    with conn:
        conn.execute(
            """
            INSERT INTO runs (id, timestamp, model, prompt_version, prompt_hash,
                              dataset_version, judge_model)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(run.id),
                run.timestamp.isoformat(),
                run.model,
                run.prompt_version,
                run.prompt_hash,
                run.dataset_version,
                run.judge_model,
            ),
        )

        conn.executemany(
            """
            INSERT INTO case_results (
                run_id, case_id,
                expected_category, predicted_category,
                expected_summary, predicted_summary,
                success, difficulty,
                latency_ms, input_tokens, output_tokens, summary_score
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    str(r.run_id),
                    r.case_id,
                    r.expected_category,
                    r.predicted_category,
                    r.expected_summary,
                    r.predicted_summary,
                    r.success,
                    r.difficulty,
                    r.latency_ms,
                    r.input_tokens,
                    r.output_tokens,
                    r.summary_score,
                )
                for r in run.result_cases
            ],
        )


def _hydrate_run(conn: sqlite3.Connection, row: sqlite3.Row) -> EvalRun:
    case_rows = conn.execute("SELECT * FROM case_results WHERE run_id = ?", (row["id"],)).fetchall()
    return EvalRun.model_validate(
        {
            **dict(row),
            "result_cases": [dict(r) for r in case_rows],
        }
    )


def get_last_run(conn: sqlite3.Connection) -> EvalRun | None:
    row = conn.execute("SELECT * FROM runs ORDER BY timestamp DESC LIMIT 1").fetchone()
    if row is None:
        return None
    return _hydrate_run(conn, row)


def get_run(conn: sqlite3.Connection, run_id: str) -> EvalRun | None:
    row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        return None
    return _hydrate_run(conn, row)


def get_number_runs(conn: sqlite3.Connection) -> int:
    count: int = conn.execute("SELECT COUNT(*) AS count FROM runs").fetchone()["count"]
    return count


def get_run_summaries(conn: sqlite3.Connection, limit: int = 20) -> list[RunSummary]:
    """Resumen ligero por run (sin hidratar los 40 casos), en orden cronológico.

    Alimenta la tendencia del reporte y la detección de drift: el accuracy se
    DERIVA de case_results en la consulta — nunca se almacena (una sola fuente
    de verdad).
    """
    rows = conn.execute(
        """
        SELECT r.id, r.timestamp, r.model, r.prompt_version, r.prompt_hash,
               AVG(c.success)       AS accuracy,
               AVG(c.summary_score) AS avg_summary_score,
               AVG(c.latency_ms)    AS avg_latency_ms
        FROM runs r
        JOIN case_results c ON c.run_id = r.id
        GROUP BY r.id
        ORDER BY r.timestamp DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [RunSummary.model_validate(dict(r)) for r in reversed(rows)]


def find_prompt_hash_conflict(conn: sqlite3.Connection, run: EvalRun) -> str | None:
    """The content hash of a stored Run whose prompt has `run`'s version but other content, if any.

    A prompt edited without bumping its version would otherwise look unchanged.
    """
    row = conn.execute(
        "SELECT DISTINCT prompt_hash FROM runs WHERE prompt_version = ? AND prompt_hash != ?",
        (run.prompt_version, run.prompt_hash),
    ).fetchone()
    return str(row[0]) if row else None
