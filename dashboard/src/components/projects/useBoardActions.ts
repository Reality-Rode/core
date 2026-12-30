import { useCallback, useRef } from "react";
import type { Board, BoardChange } from "@/lib/projectBoard";
import { studioRequest } from "@/lib/studioRequest";

export type SaveResult = { error: string | null; featureId?: string };
export type SaveChange = (change: BoardChange) => Promise<SaveResult>;

export function useBoardActions(organization: string, board: Board | null, reload: () => Promise<void>): SaveChange {
  const latest = useRef(board);
  latest.current = board;
  const saved = useRef(0);
  return useCallback(async change => {
    const revision = Math.max(latest.current?.revision ?? 0, saved.current);
    try {
      const reply = await studioRequest<{ revision: number; feature_id?: string }>(
        organization, "project-board", { revision, ...change });
      saved.current = reply.revision;
      await reload();
      return { error: null, featureId: reply.feature_id };
    } catch (failure) {
      // Reload so a refused stale change can be tried again against the current board.
      saved.current = 0;
      await reload();
      return { error: failure instanceof Error ? failure.message : "The change was not saved." };
    }
  }, [organization, reload]);
}
