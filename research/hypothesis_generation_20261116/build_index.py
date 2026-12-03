# Change the collected paper metadata at its source before rebuilding the human-readable index.
from pathlib import Path
import json, html
from collections import Counter

root=Path(__file__).resolve().parent
papers=json.loads((root/'manifest.json').read_text())
esc=html.escape
groups={'01_core_generation':'가설 생성 방법','02_evaluation':'가설 평가·신규성·검증','03_journal':'저널 연구','04_findings_workshop':'Findings·워크숍','05_preprints':'프리프린트·서베이'}
parts=['''<!doctype html><html lang="ko"><meta charset="utf-8"><title>Memstara 가설 생성 선행연구</title><style>body{font-family:system-ui,sans-serif;max-width:1100px;margin:48px auto;padding:0 24px;line-height:1.7;color:#172334;background:#f8fafc}h1,h2{line-height:1.3}article{background:white;padding:20px 24px;margin:16px 0;border:1px solid #dbe3ec;border-radius:10px}small{color:#53637a}a{color:#165bb5}pre{white-space:pre-wrap;font:inherit}nav{padding:16px;background:#eaf1fa}</style><h1>Memstara · 가설 생성 선행연구</h1><p>2026-11-16 조사 · 주요 AI 학회와 Nature 중심 · 본회의/Findings/워크숍/프리프린트 구분</p><nav><a href="READING_GUIDE_KO.txt">한국어 읽기 안내와 연구 설계 제안</a> · <a href="PAPERS.csv">논문 목록 CSV</a> · <a href="references.bib">BibTeX</a> · <a href="manifest.json">출처·검증 기록</a></nav>''']
parts.append(f'<p>총 {len(papers)}편. 기존 13편은 원래 PDF로 연결하고 새 6편을 다운로드했습니다. 기존 파일 연결은 이 저장소 안에서 유효합니다. 전수 문헌고찰이 아닌 선별 자료입니다.</p>')
for group,label in groups.items():
 parts.append(f'<h2>{esc(label)}</h2>')
 for p in papers:
  if p['group']!=group:continue
  parts.append('<article><h3>'+esc(p['title'])+'</h3><small>'+esc(f"{p['venue']} {p['year']} · {p['track']} · {p.get('pages','?')} pages")+'</small><p>'+esc(p['note_ko'])+'</p><p><a href="'+esc(p.get('file',''))+'">PDF 열기</a> · <a href="'+esc(p['source_url'])+'">공식 출처</a></p></article>')
parts.append('<h2>읽기 안내와 Memstara 연구 설계</h2><pre>'+esc((root/'READING_GUIDE_KO.txt').read_text())+'</pre></html>')
(root/'START_HERE.html').write_text(''.join(parts))
checks={'papers':len(papers),'statuses':dict(Counter(p['status'] for p in papers)),'missing_files':[p['id'] for p in papers if not (root/p.get('file','MISSING')).is_file()], 'pdf_bytes':sum(p.get('bytes',0) for p in papers)}
(root/'VALIDATION.json').write_text(json.dumps(checks,indent=2))
print(json.dumps(checks))
