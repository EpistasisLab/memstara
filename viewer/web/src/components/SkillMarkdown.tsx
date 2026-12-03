// To trace how this module is used, follow its import in OutputSkillFlow.tsx and
// SkillInstructions.tsx.
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {useState} from 'react';
import { displayMarkdown } from '../lib/displayMarkdown';
import './skill-markdown.css';
const plugins = [remarkGfm, displayMarkdown];
export default function SkillMarkdown({content,initialSource=false}:{content:string;initialSource?:boolean}) {
 const [source,setSource] = useState(initialSource);
 return <div className="skill-document">
  <div className="skill-document-views" role="group" aria-label="Instruction display">
   <button type="button" aria-pressed={!source} onClick={()=>setSource(false)}>Formatted</button>
   <button type="button" aria-pressed={source} onClick={()=>setSource(true)}>Full source</button>
  </div>
  {source ? <pre className="skill-document-source" tabIndex={0} aria-label="Full instruction source">{content}</pre>
   : <Markdown remarkPlugins={plugins} skipHtml>{content}</Markdown>}
 </div>;
}
