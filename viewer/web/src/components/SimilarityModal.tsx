// Local dependencies used here include ../types.ts and SimilarityReview.tsx.
import {useEffect, useId, useRef} from 'react';
import {createPortal} from 'react-dom';
import type {Result} from '../types';
import type {HypothesisSummaryRow} from '../lib/hypothesisSummary';
import {SimilarityDetails} from './SimilarityReview';

export default function SimilarityModal({row, results, onClose}: {row:HypothesisSummaryRow;results:Result[];onClose:()=>void}) {
  const ref=useRef<HTMLDialogElement>(null),titleId=useId();
  useEffect(()=>{
    const dialog=ref.current, previous=document.activeElement as HTMLElement|null;
    dialog?.showModal();
    return ()=>{dialog?.close();previous?.focus();};
  },[]);
  return createPortal(<dialog ref={ref} className="similarity-modal" aria-labelledby={titleId}
    onCancel={event=>{event.preventDefault();onClose();}} onClick={event=>{
      if(event.target!==event.currentTarget)return;
      const box=event.currentTarget.getBoundingClientRect();
      if(event.clientX<box.left||event.clientX>box.right||event.clientY<box.top||event.clientY>box.bottom)onClose();
    }}>
    <header className="similarity-modal-header"><div><h2 id={titleId}>Selected feature mappings</h2>
      <p>{row.pipeline} · Pipeline {row.pipelineNumber??'—'} · Replicate {row.replicateNumber??row.scheduledReplicate??'—'} · Result {row.resultId??'—'} · Task {row.taskId??'—'}</p>
      <p>{row.hypothesisSkill} · {row.runTag}</p></div><button type="button" autoFocus onClick={onClose}>Close</button></header>
    <div className="similarity-modal-body"><SimilarityDetails results={results}/></div>
  </dialog>,document.body);
}
