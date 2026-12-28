import { useCallback, useEffect, useRef, useState } from "react";
import { loadWorkflow } from "./api";
import { createWorkflowSnapshot, initialWorkflowSnapshot } from "./workflowSnapshot";

export function useWorkflowSnapshot(follow: boolean) {
  const [snapshot, setSnapshot] = useState(initialWorkflowSnapshot);
  const controller = useRef<ReturnType<typeof createWorkflowSnapshot> | null>(null);

  useEffect(() => {
    const current = createWorkflowSnapshot(loadWorkflow, () => document.visibilityState === "visible", setSnapshot);
    controller.current = current;
    document.addEventListener("visibilitychange", current.visibilityChanged);
    void current.refresh();
    return () => {
      document.removeEventListener("visibilitychange", current.visibilityChanged);
      current.stop();
      controller.current = null;
    };
  }, []);

  useEffect(() => {
    controller.current?.setFollow(follow);
  }, [follow]);

  const refresh = useCallback(() => {
    void controller.current?.refresh();
  }, []);

  return { ...snapshot, refresh };
}
