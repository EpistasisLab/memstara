# The overview belongs at the beginning of the compiled Methods figure set.
"""Prepend the overview to Methods PDFs without duplicating an existing front page."""
from pathlib import Path
import fitz
import re
ROOT = Path(__file__).resolve().parents[1]
for language in ('KR', 'EN'):
    overview_path = ROOT / 'docs' / 'memstara_flowcharts' / f'memstara_flowchart_overview_{language}.pdf'
    swimlane_path = ROOT / 'docs' / 'memstara_flowcharts' / f'memstara_agent_swimlane_{language}.pdf'
    if swimlane_path.exists():
        overview_path = swimlane_path
    if not overview_path.exists():
        continue
    with fitz.open(overview_path) as overview:
        if len(overview) != 1:
            raise ValueError('Overview must contain exactly one page')
        for name in ('memstara_methods_flowcharts', 'memstara_unified_flowchart'):
            target = ROOT / 'docs' / 'memstara_flowcharts' / f'{name}_{language}.pdf'
            if not target.exists():
                continue
            with fitz.open(target) as source:
                keywords = source.metadata.get('keywords', '') or ''
                start = 1 if keywords.startswith('memstara-overview-prefixed') else 0
                previous_review = re.search(r'review-pages=(\d+)', keywords)
                review_count = int(previous_review.group(1)) if previous_review else 0
                result = fitz.open()
                result.insert_pdf(overview)
                result.insert_pdf(source, from_page=start, to_page=len(source)-review_count-1)
                keywords = 'memstara-overview-prefixed'
                review_path = ROOT / 'docs' / 'memstara_flowcharts' / f'memstara_methods_meeting_review_{language}.pdf'
                if name == 'memstara_methods_flowcharts' and review_path.exists():
                    with fitz.open(review_path) as review:
                        result.insert_pdf(review)
                        keywords += f';review-pages={len(review)}'
                result.set_metadata({**source.metadata, 'keywords': keywords})
                temporary = target.with_suffix('.pending.pdf')
                result.save(temporary, garbage=4, deflate=True)
                print(target.name, len(result), 'pages')
                result.close()
            temporary.replace(target)
