import { useMemo, useRef, useSyncExternalStore } from "react";
import { createBoardSaver, savingStore, type Board, type SaveChange } from "@/lib/projectBoard";
import { studioRequest } from "@/lib/studioRequest";

export const useSaving = () => useSyncExternalStore(savingStore.subscribe, savingStore.get);

export function useBoardActions(organization: string, board: Board | null, reload: () => Promise<void>): SaveChange {
  const latest = useRef(board);
  latest.current = board;
  return useMemo(() => createBoardSaver({
    revision: () => latest.current?.revision ?? 0,
    send: body => studioRequest(organization, "project-board", body),
    reload,
  }), [organization, reload]);
}
