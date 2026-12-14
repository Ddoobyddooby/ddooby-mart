"use client";

import { useEffect, useState, useSyncExternalStore } from "react";

import { createCollectionsApi, putFileWithXhr } from "@/lib/admin/collections-client";
import type { AdminCollection } from "@/lib/admin/collections-types";
import { UploadController, type MachineDeps, type MachineState } from "@/lib/admin/upload-machine";

function browserDeps(storageOrigin: string | null): MachineDeps {
  return { api: createCollectionsApi(), put: putFileWithXhr, now: () => Date.now(), storageOrigin };
}

/**
 * 업로드 상태 머신을 화면에 묶는다. 화면을 떠나면 진행 중인 요청을 끊고, 올리는 중에 창을 닫으려 하면 브라우저가 확인을 묻는다.
 * existing이 있으면 상세 화면의 이어 올리기.
 */
export function useUploadController(storageOrigin: string | null, existing?: AdminCollection): [UploadController, MachineState] {
  const [controller] = useState(() =>
    existing ? UploadController.forExisting(browserDeps(storageOrigin), existing) : new UploadController(browserDeps(storageOrigin)),
  );
  const state = useSyncExternalStore(controller.subscribe, controller.getState, controller.getState);

  useEffect(() => () => controller.abortInFlight(), [controller]);

  const busy = controller.busy();
  useEffect(() => {
    if (!busy) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [busy]);

  return [controller, state];
}
