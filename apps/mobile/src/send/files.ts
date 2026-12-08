// The list of chosen files as a state machine. One file moves
//   waiting -> uploading -> checking -> ready
// and from waiting, uploading or checking it can go to failed (try again puts it back to waiting) or to
// rejected (it can only be removed). Settings can be changed in every state: that is the point of uploading
// in the background.
import type { Options } from "../shared/estimate";
import { DEFAULTS, counted, type Picked, type SendFile } from "./logic";

export type FilesState = {
  files: SendFile[];
  /** The file whose settings are shown when there are several. */
  openKey: string | null;
  /** Counts every file ever added, so keys are never reused. */
  seq: number;
};

export const NO_FILES: FilesState = { files: [], openKey: null, seq: 0 };

export type FilesAction =
  | { type: "add"; rows: { file: Picked; refusal: string | null }[] }
  | { type: "start"; key: string }
  | { type: "progress"; key: string; fraction: number }
  | { type: "checking"; key: string }
  | { type: "ready"; key: string; documentId: string; pageCount: number }
  | { type: "fail"; key: string; message: string; rejected: boolean }
  | { type: "retry"; key: string }
  | { type: "remove"; key: string }
  | { type: "options"; key: string; change: Partial<Options> }
  | { type: "pages"; key: string; some: boolean }
  | { type: "sameForAll"; key: string }
  | { type: "open"; key: string }
  | { type: "blackAndWhite" }
  | { type: "clear" };

const IN_FLIGHT = new Set(["waiting", "uploading", "checking"]);

function patch(state: FilesState, key: string, change: (f: SendFile) => SendFile): FilesState {
  let touched = false;
  const files = state.files.map((f) => {
    if (f.key !== key) return f;
    const next = change(f);
    if (next !== f) touched = true;
    return next;
  });
  return touched ? { ...state, files } : state;
}

/** The open file must be one whose settings can be shown; otherwise the first such file. */
function withOpen(state: FilesState): FilesState {
  const can = counted(state.files);
  const openKey = can.some((f) => f.key === state.openKey) ? state.openKey : can[0]?.key ?? null;
  return openKey === state.openKey ? state : { ...state, openKey };
}

export function filesReducer(state: FilesState, a: FilesAction): FilesState {
  switch (a.type) {
    case "add": {
      let seq = state.seq;
      const added = a.rows.map(({ file, refusal }): SendFile => ({
        key: `f${++seq}`, uri: file.uri, name: file.name, size: file.size ?? 0,
        status: refusal ? "rejected" : "waiting", progress: 0, documentId: null, pageCount: null, error: refusal,
        opts: DEFAULTS, somePages: false,
      }));
      return added.length ? withOpen({ ...state, files: [...state.files, ...added], seq }) : state;
    }
    case "start":
      return patch(state, a.key, (f) => (f.status === "waiting" ? { ...f, status: "uploading", progress: 0, error: null } : f));
    case "progress":
      return patch(state, a.key, (f) => (f.status === "uploading" && a.fraction > f.progress ? { ...f, progress: Math.min(1, a.fraction) } : f));
    case "checking":
      return patch(state, a.key, (f) => (f.status === "uploading" ? { ...f, status: "checking", progress: 1 } : f));
    case "ready":
      return patch(state, a.key, (f) => (IN_FLIGHT.has(f.status) ? { ...f, status: "ready", progress: 1, documentId: a.documentId, pageCount: a.pageCount, error: null } : f));
    case "fail":
      return withOpen(patch(state, a.key, (f) => (IN_FLIGHT.has(f.status) ? { ...f, status: a.rejected ? "rejected" : "failed", progress: 0, error: a.message } : f)));
    case "retry":
      return patch(state, a.key, (f) => (f.status === "failed" ? { ...f, status: "waiting", progress: 0, error: null } : f));
    case "remove": {
      const files = state.files.filter((f) => f.key !== a.key);
      return files.length === state.files.length ? state : withOpen({ ...state, files });
    }
    case "options":
      return patch(state, a.key, (f) => ({ ...f, opts: { ...f.opts, ...a.change } }));
    case "pages":
      return patch(state, a.key, (f) => (a.some ? { ...f, somePages: true } : { ...f, somePages: false, opts: { ...f.opts, pageRange: null } }));
    case "sameForAll": {
      // Colour, sides and copies of one file for every file. Not the page range: that belongs to one document.
      const from = state.files.find((f) => f.key === a.key);
      if (!from) return state;
      return { ...state, files: state.files.map((f) => ({ ...f, opts: { ...f.opts, color: from.opts.color, duplex: from.opts.duplex, copies: from.opts.copies } })) };
    }
    case "open":
      return withOpen({ ...state, openKey: a.key });
    case "blackAndWhite":
      // A shop that does not print in colour: no file may ask for it, whatever was chosen before.
      return state.files.some((f) => f.opts.color) ? { ...state, files: state.files.map((f) => (f.opts.color ? { ...f, opts: { ...f.opts, color: false } } : f)) } : state;
    case "clear":
      return { ...NO_FILES, seq: state.seq };
  }
}
