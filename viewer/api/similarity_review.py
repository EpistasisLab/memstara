# For concrete inputs and expected outcomes, see ../../tests/test_export_files.py.
"""Read-only review of receipt-verified selected mappings, matching the UI policy."""
import math


def review(result):
    selected = set(result.get('columns_used') or []) - {result.get('y_column')}
    search = (result.get('evaluation') or {}).get('selection_search') or {}
    rows = search.get('mappings', []) if search.get('version') == 'cosine_ranked_unique_combinations_v1' else []
    mappings, covered, invalid = [], set(), False
    for row in rows:
        if row.get('column') not in selected:
            continue
        score = row.get('similarity_score')
        if (not row.get('retrieval_id') or not row.get('matcher_query') or type(score) not in (int, float)
                or not math.isfinite(score) or not -1 <= score <= 1):
            invalid = True
            continue
        covered.add(row['column'])
        mappings.append({**row, 'question_id': search.get('question_id'), 'below_threshold': int(score < 0.8)})
    unknown = invalid or not selected or bool(selected - covered)
    low = [m for m in mappings if m['below_threshold']]
    return {'has_low_similarity': 1 if low else None if unknown else 0,
            'similarity_status': 'low' if low else 'unknown' if unknown else 'clear',
            'similarity_warning_threshold': 0.8,
            'low_similarity_feature_count': len({m['column'] for m in low}),
            'similarity_scores_incomplete': bool(unknown),
            'minimum_selected_similarity': min((m['similarity_score'] for m in mappings), default=None),
            'selected_feature_mappings': mappings}


def linked_reviews(results):
    return [{**{key: result.get(key) for key in ('result_uid', 'run_tag', 'pipeline_id', 'pipeline_name',
              'pipeline_number', 'replicate_number', 'trial', 'result_id', 'task_id')}, **review(result)}
            for result in results]
