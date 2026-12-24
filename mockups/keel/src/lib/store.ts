import { create } from "zustand";

export type Density = "comfortable" | "compact";
export type WorkspaceId = "production" | "staging";

export type Gates = {
  outcome: number;
  tool: number;
  knowledge: number;
  passk: number;
  cost: number;
};

export type NoticePrefs = {
  silent: boolean;
  ci: boolean;
  stale: boolean;
};

type Persisted = {
  density: Density;
  collapsed: boolean;
  workspace: WorkspaceId;
  gates: Gates;
  notices: NoticePrefs;
  decisions: Record<string, "accepted" | "dismissed">;
};

type UiState = Persisted & {
  mobileOpen: boolean;
  paletteOpen: boolean;
  hydrated: boolean;
  setDensity: (density: Density) => void;
  toggleCollapsed: () => void;
  setCollapsed: (collapsed: boolean) => void;
  setMobileOpen: (open: boolean) => void;
  setPaletteOpen: (open: boolean) => void;
  setWorkspace: (workspace: WorkspaceId) => void;
  setGate: (key: keyof Gates, value: number) => void;
  setNotice: (key: keyof NoticePrefs, value: boolean) => void;
  decideProposal: (id: string, decision: "accepted" | "dismissed") => void;
  hydrate: () => void;
};

const KEY = "keel-ui";

export const defaultGates: Gates = {
  outcome: 0.7,
  tool: 0.85,
  knowledge: 0.8,
  passk: 0.85,
  cost: 0.85,
};

const defaults: Persisted = {
  density: "comfortable",
  collapsed: false,
  workspace: "production",
  gates: defaultGates,
  notices: { silent: true, ci: true, stale: true },
  decisions: {},
};

function readPersisted(): Partial<Persisted> | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<Persisted>;
    return parsed;
  } catch {
    return null;
  }
}

function writePersisted(state: UiState) {
  if (typeof window === "undefined") return;
  const slice: Persisted = {
    density: state.density,
    collapsed: state.collapsed,
    workspace: state.workspace,
    gates: state.gates,
    notices: state.notices,
    decisions: state.decisions,
  };
  localStorage.setItem(KEY, JSON.stringify(slice));
}

export const useUi = create<UiState>((set, get) => ({
  ...defaults,
  mobileOpen: false,
  paletteOpen: false,
  hydrated: false,
  setDensity: (density) => {
    set({ density });
    writePersisted(get());
  },
  toggleCollapsed: () => {
    set({ collapsed: !get().collapsed });
    writePersisted(get());
  },
  setCollapsed: (collapsed) => {
    set({ collapsed });
    writePersisted(get());
  },
  setMobileOpen: (mobileOpen) => set({ mobileOpen }),
  setPaletteOpen: (paletteOpen) => set({ paletteOpen }),
  setWorkspace: (workspace) => {
    set({ workspace });
    writePersisted(get());
  },
  setGate: (key, value) => {
    set({ gates: { ...get().gates, [key]: value } });
    writePersisted(get());
  },
  setNotice: (key, value) => {
    set({ notices: { ...get().notices, [key]: value } });
    writePersisted(get());
  },
  decideProposal: (id, decision) => {
    set({ decisions: { ...get().decisions, [id]: decision } });
    writePersisted(get());
  },
  hydrate: () => {
    const saved = readPersisted();
    if (!saved) {
      set({ hydrated: true });
      return;
    }
    set({
      density: saved.density ?? defaults.density,
      collapsed: saved.collapsed ?? defaults.collapsed,
      workspace: saved.workspace ?? defaults.workspace,
      gates: { ...defaultGates, ...saved.gates },
      notices: { ...defaults.notices, ...saved.notices },
      decisions: saved.decisions ?? {},
      hydrated: true,
    });
  },
}));
