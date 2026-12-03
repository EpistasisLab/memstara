# Preserving the local paper identity lets an index entry point to an existing download.
"""Collect public papers; reuse local PDFs without duplicating them."""
import csv, hashlib, html, json, os, re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import requests
import fitz
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
OLD = ROOT.parents[1] / 'papers/memstara_related_research_20261001'
DATE = '2026-11-16'
NOTES = {
 'hyporefine': ('01_core_generation', '문헌 기반·데이터 기반·결합 조건을 비교하는 가장 직접적인 선행연구. Memstara의 CSV 비노출 생성과는 입력 조건이 다르므로 구분할 것.'),
 'hyper': ('01_core_generation', '문헌 근거와 추론 과정을 함께 평가하는 가설 생성. 출처가 있다는 사실과 근거가 주장을 지지하는지는 별도 평가해야 함.'),
 'scimon': ('01_core_generation', '문헌에서 영감을 검색하고 기존 연구와 비교하며 새 아이디어를 수정. 신규성 평가 설계에 참고.'),
 'moose_chem': ('01_core_generation', '연구 배경·영감 검색·가설 생성·순위화를 분리. 시간적으로 분리된 논문 재발견 평가를 참고하되 임상 일반화는 별도 문제.'),
 'ctrlhgen': ('01_core_generation', '지식 그래프의 논리 가설을 사용자 조건에 맞게 생성. 자연어 임상 가설과 과제가 다르지만 제약 준수·중복 통제에 참고.'),
 'hypobootstrap': ('01_core_generation', '객체·관계·기능 가설을 단계적으로 생성하고 확인하는 귀납 추론. 생의학 실험 검증과 동일한 평가로 보지 않을 것.'),
 'popper': ('02_evaluation', '자유형 가설의 측정 가능한 함의를 반증 실험으로 검토하고 순차 검정 오류를 통제. 예측 성능과 가설 검증을 구분하는 핵심 참고문헌.'),
 'discoverybench': ('02_evaluation', '데이터 기반 발견을 다단계 과제로 평가. 질문·관계·조건 등 실패 지점을 나누어 보는 평가 설계에 참고.'),
 'co_scientist': ('03_journal', '여러 에이전트가 가설을 생성·토론·개선하며 일부 생의학 응용에서 실험 검증. 내부 순위 상승과 독립적 실험 성공을 분리해 읽을 것.'),
 'moose': ('04_findings_workshop', '개방형 과학 가설 발견의 초기 비교 대상. ACL Findings이며 본회의 논문과 구별.'),
 'hypogenic': ('04_findings_workshop', '데이터에서 자연어 가설을 생성하는 기본 비교 방법. NLP4Science 워크숍 논문이며 본회의와 구별.'),
 'hypothesis_survey': ('05_preprints', '가설 생성 접근법을 넓게 찾아보기 위한 서베이. 이번 수집에서는 학회 채택을 확정하지 않고 프리프린트로 분류.'),
 'validation_survey': ('05_preprints', '생성과 검증의 방법·데이터셋을 함께 정리하는 보조 자료. 프리프린트로 분류.'),
}
items=[]
for p in json.loads((OLD/'manifest.json').read_text()):
 if p['id'] in NOTES:
  group,note=NOTES[p['id']]
  items.append(dict(id=p['id'],title=p['title'],year=p['year'],venue=p['venue'],track=p['track'],authors=p.get('authors',[]),doi=p.get('doi',''),source_url=p['source_url'],pdf_url=p['pdf_url'],group=group,note_ko=note,existing=str(OLD/p['file'])))
items += [
 dict(id='human_ideas',title='Can LLMs Generate Novel Research Ideas? A Large-Scale Human Study with 100+ NLP Researchers',year=2025,venue='ICLR',track='Main conference',authors=['Chenglei Si','Diyi Yang','Tatsunori Hashimoto'],doi='',source_url='https://proceedings.iclr.cc/paper_files/paper/2025/hash/ea94957d81b1c1caf87ef5319fa6b467-Abstract-Conference.html',pdf_url='https://proceedings.iclr.cc/paper_files/paper/2025/file/ea94957d81b1c1caf87ef5319fa6b467-Paper-Conference.pdf',group='02_evaluation',note_ko='인간 연구자와 LLM 아이디어를 블라인드 평가. 신규성·실행 가능성·다양성·자기평가를 분리하고 사람 평가의 필요성을 검토할 핵심 연구.'),
 dict(id='moose_star',title='MOOSE-Star: Unlocking Tractable Training for Scientific Discovery by Breaking the Complexity Barrier',year=2026,venue='ICML',track='Main conference',authors=['Zonglin Yang','Lidong Bing'],doi='',source_url='https://proceedings.mlr.press/v306/yang26d.html',pdf_url='https://raw.githubusercontent.com/mlresearch/v306/main/assets/yang26d/yang26d.pdf',group='01_core_generation',note_ko='배경에서 가설을 만드는 과정을 검색·조합 등의 하위 과제로 분해하여 학습. 프롬프트와 스킬만 비교하는 방법을 넘어 학습 기반 생성과 비교할 때 참고.'),
 dict(id='hypokg',title='HypoKG: Evidence-Disciplined Biomedical Hypothesis Generation Beyond Endpoint Knowledge',year=2026,venue='EMNLP',track='Findings (not main conference)',authors=['Dominic Okonkwo','Adetayo O. Okunoye','I. Budak Arpinar'],doi='10.18653/2026.findings-emnlp.1376',source_url='https://aclanthology.org/2026.findings-emnlp.1376/',pdf_url='https://aclanthology.org/2026.findings-emnlp.1376.pdf',group='04_findings_workshop',note_ko='생의학 KG의 경로 제공 조건과 경로 교란을 비교. 문장 품질과 근거 충실도가 다를 수 있음을 보여 주며 Memstara의 지식 조건 실험에 직접 관련.'),
 dict(id='calibrated_prior',title='Exploiting LLMs for Automatic Hypothesis Assessment via a Logit-Based Calibrated Prior',year=2025,venue='NeurIPS',track='Main conference',authors=['Yue Gong','Raul Castro Fernandez'],doi='10.52202/085713-1215',source_url='https://proceedings.neurips.cc/paper_files/paper/2025/hash/338b4df24eeed6767d6f72b983b845ce-Abstract-Conference.html',pdf_url='https://proceedings.neurips.cc/paper_files/paper/2025/file/338b4df24eeed6767d6f72b983b845ce-Paper-Conference.pdf',group='02_evaluation',note_ko='LLM 사전분포로 관측 상관의 놀라움을 평가하고 가설 순위를 매김. 강한 상관·새로운 관계·과학적 중요성을 별도로 다루는 데 참고.'),
 dict(id='hypobench',title='HypoBench: Towards Systematic and Principled Benchmarking for Hypothesis Generation',year=2025,venue='arXiv',track='Preprint; venue not independently confirmed; v2 revised 2026-02-10',authors=['Haokun Liu','Sicong Huang','Jingyu Hu','Yangqiaoyu Zhou','Chenhao Tan'],doi='10.48550/arXiv.2504.11524',source_url='https://arxiv.org/abs/2504.11524',pdf_url='https://arxiv.org/pdf/2504.11524v2',group='05_preprints',note_ko='실제·합성 데이터에서 가설의 유용성·일반화·정답 가설 발견을 구분해 평가. 정답이 있는 합성 평가와 실제 코호트 평가를 병행하는 설계에 참고.'),
 dict(id='ai_scientist_nature',title='Towards end-to-end automation of AI research',year=2026,venue='Nature',track='Journal research article',authors=[],doi='10.1038/s41586-026-10265-5',source_url='https://www.nature.com/articles/s41586-026-10265-5',pdf_url='https://www.nature.com/articles/s41586-026-10265-5.pdf',group='03_journal',note_ko='아이디어 생성부터 실험·원고 작성까지 연결하는 인접 연구. 가설 생성 방법 자체의 기여와 전체 자동화 시스템의 기여를 구분하기 위한 비교 자료.'),
]

def get(url):
 r=requests.get(url,timeout=45,headers={'User-Agent':'Mozilla/5.0 (research literature collection)'})
 r.raise_for_status()
 return r

def collect(p):
 p['accessed_on']=DATE
 errors=[]
 try:
  r=get(p['source_url']); soup=BeautifulSoup(r.text,'html.parser')
  meta=soup.find('meta',attrs={'name':'citation_title'})
  p['landing_title']=meta.get('content') if meta else soup.title.get_text(' ',strip=True) if soup.title else ''
  p['landing_status']='retrieved'
  if not p['authors']:
   p['authors']=[m.get('content','') for m in soup.find_all('meta',attrs={'name':'citation_author'})]
  links=[]
  for a in soup.find_all('a',href=True):
   u=requests.compat.urljoin(r.url,a['href'])
   if any(s in u for s in ['github.com/','huggingface.co/','Supplementary','supplemental']): links.append(u)
  p['resource_links']=sorted(set(links))
 except Exception as e:
  p['landing_status']='failed';errors.append(str(e))
 folder=ROOT/'pdfs'/p['group'];folder.mkdir(parents=True,exist_ok=True)
 target=folder/f"{p['year']}_{p['id']}.pdf"
 try:
  if p.get('existing'):
   if not target.exists(): target.symlink_to(os.path.relpath(p['existing'],folder))
   p['acquisition']='reused_local_symlink'
  elif target.exists(): p['acquisition']='already_downloaded'
  else:
   r=get(p['pdf_url'])
   if not r.content.startswith(b'%PDF-'): raise ValueError('Response is not a PDF')
   target.write_bytes(r.content);p['acquisition']='downloaded'
  data=target.read_bytes()
  if not data.startswith(b'%PDF-'): raise ValueError('Invalid PDF header')
  with fitz.open(target) as doc:
   p['pages']=len(doc); text=' '.join(page.get_text() for page in list(doc)[:2])
  tokens=set(re.findall(r'[a-z]{3,}',p['title'].lower()))
  found=set(re.findall(r'[a-z]{3,}',text.lower()))
  p['title_token_match']=round(len(tokens&found)/max(1,len(tokens)),3)
  p['status']='verified_pdf' if p['title_token_match']>=.7 else 'needs_title_review'
  p['bytes']=len(data);p['sha256']=hashlib.sha256(data).hexdigest();p['file']=str(target.relative_to(ROOT))
 except Exception as e: p['status']='download_failed'; errors.append(str(e))
 p['errors']=errors
 print(p['id'],p['status'],p.get('pages'),flush=True)
 return p

if __name__=='__main__':
 with ThreadPoolExecutor(max_workers=5) as pool: results=list(pool.map(collect,items))
 results.sort(key=lambda p:(p['group'],p['year'],p['id']))
 (ROOT/'manifest.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
 fields=['id','title','year','venue','track','note_ko','source_url','pdf_url','file','status','acquisition','pages','sha256','landing_status']
 with (ROOT/'PAPERS.csv').open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(results)
 bib=[]
 for p in results:
  kind='article' if p['group']=='03_journal' else 'misc' if p['group']=='05_preprints' else 'inproceedings'
  venuekey='journal' if kind=='article' else 'howpublished' if kind=='misc' else 'booktitle'
  bib.append('@'+kind+'{'+p['id']+',\n'+',\n'.join('  '+k+' = {'+str(v)+'}' for k,v in dict(title=p['title'],author=' and '.join(p['authors']),year=p['year'],url=p['source_url'],doi=p['doi'],**{venuekey:p['venue'], 'note':p['track']}).items())+'\n}')
 (ROOT/'references.bib').write_text('\n\n'.join(bib))
 print(json.dumps({'total':len(results),'verified':sum(p['status']=='verified_pdf' for p in results),'new':sum(p.get('acquisition')=='downloaded' for p in results)},ensure_ascii=False))
