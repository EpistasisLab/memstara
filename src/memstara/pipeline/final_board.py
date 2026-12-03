# To trace how this module is used, follow its import in board.py and ../rebuild_report.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_bounded_pipeline_reads.py.
"""Read final report inputs and archive historical evidence without a run-sized MCP message."""

from contextlib import asynccontextmanager
import json
import os
from uuid import uuid4

import asyncpg

from memstara.blackboard import dsn
from memstara.board_records import BOARD_DETAIL_COLUMNS, decode_board_row
from memstara.pipeline.board_reads import BoardReadError, TRANSIENT, verified_read


@asynccontextmanager
async def task_cursor(tag, detailed):
    if not tag:
        raise ValueError("A final board read requires a run tag")
    columns = BOARD_DETAIL_COLUMNS if detailed else "trial, status, error"
    query = f"SELECT {columns} FROM memstara_blackboard WHERE run_tag=$1 ORDER BY trial, task_id"
    try:
        conn = await asyncpg.connect(dsn(), timeout=10, command_timeout=30)
        try:
            async with conn.transaction(isolation="repeatable_read", readonly=True):
                yield conn.cursor(query, tag, prefetch=4)
        finally:
            await conn.close()
    except asyncpg.PostgresError as exc:
        code = type(exc).__name__
        raise BoardReadError(code, code in TRANSIENT) from exc


async def report_tasks(tag, directory, *, detailed):
    async def read():
        async with task_cursor(tag, detailed) as cursor:
            return [decode_board_row(row) async for row in cursor]

    return await verified_read(read, directory=directory,
                               operation={"tool": "final_report_inputs", "run_tag": tag, "detailed": detailed})


# For a worked input to archive_board(), see
# test_interrupted_board_archive_preserves_previous_snapshot in
# ../../../tests/test_bounded_pipeline_reads.py.
async def archive_board(tag, directory):
    """Publish one consistent snapshot. A failed read can only discard its own temporary file."""
    async def write():
        count = 0
        unfinished = []
        temporary = directory / f".board-{uuid4().hex}.tmp"
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                stream.write('{"tasks":[')
                async with task_cursor(tag, True) as cursor:
                    async for record in cursor:
                        row = decode_board_row(record)
                        if count:
                            stream.write(",\n")
                        stream.write(json.dumps(row, ensure_ascii=False, default=str))
                        count += 1
                        if row["status"] != "done":
                            unfinished.append(row["task_id"])
                stream.write(f'],"count":{count}}}')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, directory / "board.json")
        finally:
            temporary.unlink(missing_ok=True)
        return count, unfinished

    return await verified_read(write, directory=directory,
                               operation={"tool": "final_board_archive", "run_tag": tag})
