# To trace how this module is used, follow its import in main.py.
# For concrete inputs and expected outcomes, see ../../tests/test_generation_review.py.
"""Paged, read-only generation-review index; never loads trace bodies for a list."""
import asyncio
import json

from continuations import tags
from export_records import read
from linked_outputs import decoded
import run_artifacts as archive


async def result_index(run_tag, offset=0, limit=20):
    scope = await asyncio.to_thread(tags, run_tag)
    async def fetch(conn):
        total = await conn.fetchval('SELECT count(*) FROM memstara_results WHERE run_tag=ANY($1::text[])', scope)
        rows = await conn.fetch('''SELECT result_id, task_id, question_id, run_tag, trial, perspective,
            evaluation->'skills'->'hypothesis' AS hypothesis_skills
            FROM memstara_results WHERE run_tag=ANY($1::text[])
            ORDER BY result_id LIMIT $2 OFFSET $3''', scope, limit, offset)
        return total, [decoded(row) for row in rows]
    total, rows = await read(fetch, 'developer generation result index')
    def decorate():
        configs = {tag: archive.config_for(tag) or {} for tag in {r['run_tag'] for r in rows}}
        for row in rows:
            skills = row.get('hypothesis_skills')
            if isinstance(skills, str):
                skills = json.loads(skills)
            row['hypothesis_skills'] = skills if isinstance(skills, list) else []
            config = configs[row['run_tag']]
            row.update(archive.result_identity(config, row['run_tag'], row['trial']))
            titles = {s['id']: s.get('title', s['id']) for s in
                      ((config.get('combination_plan') or {}).get('skills') or {}).get('hypothesis', [])}
            row['skill_titles'] = [titles.get(name, name) for name in row.get('hypothesis_skills') or []]
        return rows
    return {'run_tag': run_tag, 'run_tags': scope, 'total': total, 'offset': offset, 'limit': limit,
            'results': await asyncio.to_thread(decorate), 'review_loading': 'on_demand_per_result'}
