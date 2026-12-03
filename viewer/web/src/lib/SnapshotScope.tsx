// To trace how this module is used, follow its import in ../store/viewer.ts and
// ../panels/TelemetryPanel.tsx.
import { createContext } from 'react';
import type { Snapshot } from '../types';
/** A scoped reader never mutates the global Experiments or another open window. */
export const SnapshotScope = createContext<Snapshot | null | undefined>(undefined);
