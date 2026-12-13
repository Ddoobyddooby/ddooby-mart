"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { X } from "lucide-react";

import { UploadNotice, UploadProgressSummary } from "@/components/admin/collections/upload-notice";
import { UploadSlots } from "@/components/admin/collections/upload-slots";
import { useUploadController } from "@/components/admin/collections/use-upload-controller";
import { Button } from "@/components/ui/button";
import type { AdminCollection } from "@/lib/admin/collections-types";

/**
 * 상세 화면의 이어 올리기('올리는 중' 수집). 확인 안 된 장은 사진을 다시 골라 그 장만 올린다.
 * 모든 장이 확인되면 자동으로 완료(finalize)하고 화면을 서버 상태로 새로 그린다.
 */
export function ResumeUploader({ collection, storageOrigin }: { collection: AdminCollection; storageOrigin: string | null }) {
  const router = useRouter();
  const [controller, state] = useUploadController(storageOrigin, collection);
  const path = `/admin/collections/${collection.id}`;

  useEffect(() => {
    if (state.phase === "done" || state.phase === "cancelled" || state.phase === "stale") router.refresh();
  }, [state.phase, router]);

  const allVerified = state.slots.length > 0 && state.slots.every((slot) => slot.state.kind === "verified");
  return (
    <section aria-labelledby="resume-title" className="flex flex-col gap-4">
      <div>
        <h2 id="resume-title" className="text-lg font-bold">
          이어 올리기
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">확인되지 않은 사진만 다시 골라 올려요. 모든 사진이 확인되면 자동으로 완료돼요.</p>
      </div>
      <UploadNotice state={state} retryPath={path} />
      <UploadProgressSummary state={state} />
      <UploadSlots
        slots={state.slots}
        collectionId={state.collectionId}
        disabled={state.phase !== "uploading"}
        actions={{ onRetry: (position) => void controller.retry(position), onReplace: (position, file) => void controller.replaceFile(position, file) }}
      />
      <div className="flex flex-wrap gap-2">
        {state.phase === "uploading" && allVerified ? (
          <Button type="button" onClick={() => void controller.finalize()}>
            완료하기
          </Button>
        ) : null}
        {state.phase === "uploading" || state.phase === "finalizing" ? (
          <Button type="button" variant="outline" onClick={() => void controller.cancel()}>
            <X aria-hidden />
            수집 취소
          </Button>
        ) : null}
      </div>
    </section>
  );
}
