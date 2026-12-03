// To trace how this module is used, follow its import in WindowWorkspace.tsx and
// ../panels/PipelineWorkspace.tsx.
import {createContext} from "react";

// Only the active workspace may populate its window header.
export const WorkspaceHeaderContext=createContext<HTMLDivElement|null>(null);
