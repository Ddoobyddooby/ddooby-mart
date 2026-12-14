"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

import { CancelCollectionControl, cancelledQuery } from "@/components/admin/collections/cancel-collection";
import { UploadNotice, UploadProgressSummary } from "@/components/admin/collections/upload-notice";
import { UploadSlots } from "@/components/admin/collections/upload-slots";
import { useUploadController } from "@/components/admin/collections/use-upload-controller";
import { Button } from "@/components/ui/button";
import type { AdminCollection } from "@/lib/admin/collections-types";

/**
 * 상세 화면의 이어 올리기('올리는 중' 수집). 열리면 확인 전 장마다 서버에 원본이 있는지 먼저 알아본다:
 * - 있으면(올렸지만 확인 전에 끊김) 그 사진으로 확인하거나 다른 사진으로 바꾼다
 * - 없으면 사진을 다시 골라 그 장만 올린다
 * 모든 장이 확인되면 자동으로 완료(finalize)하고 화면을 서버 상태로 새로 그린다.
 */
export function ResumeUploader({ collection, storageOrigin }: { collection: AdminCollection; storageOrigin: string | null }) {
  const router = useRouter();
  const [controller, state] = useUploadController(storageOrigin, collection);
  const path = `/admin/collections/${collection.id}`;

  useEffect(() => {
    void controller.resume();
  }, [controller]);

  useEffect(() => {
    if (state.phase === "done" || state.phase === "stale") router.refresh();
    if (state.phase === "cancelled") router.replace(`${path}${cancelledQuery(state.objectsDeleted)}`);
  }, [state.phase, state.objectsDeleted, router, path]);

  const allVerified = state.slots.length > 0 && state.slots.every((slot) => slot.state.kind === "verified");
  return (
    <section aria-labelledby="resume-title" className="flex flex-col gap-4">
      <div>
        <h2 id="resume-title" className="text-lg font-bold">
          이어 올리기
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          확인되지 않은 사진만 이어서 해요. 이미 올라간 사진은 그대로 확인하거나 다른 사진으로 바꿀 수 있어요. 이 화면에서 올려 확인한 사진만 있으면 자동으로 완료되고, 그 밖의 사진이 있으면 사진을 보고 &lsquo;완료하기&rsquo;를 눌러요.
        </p>
      </div>
      <UploadNotice state={state} retryPath={path} />
      <UploadProgressSummary state={state} />
      <UploadSlots
        slots={state.slots}
        collectionId={state.collectionId}
        disabled={state.phase !== "uploading"}
        actions={{
          onRetry: (position) => void controller.retry(position),
          onReplace: (position, file) => void controller.replaceFile(position, file),
          onConfirmServerCopy: (position) => void controller.confirmServerCopy(position),
        }}
      />
      <div className="flex flex-wrap gap-2">
        {state.phase === "uploading" && allVerified ? (
          <Button type="button" onClick={() => void controller.finalize()}>
            완료하기
          </Button>
        ) : null}
        <CancelCollectionControl state={state} onConfirm={() => void controller.cancel()} />
      </div>
    </section>
  );
}
