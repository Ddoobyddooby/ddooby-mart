"use client";

import { useId, useState } from "react";
import { useRouter } from "next/navigation";
import { CircleAlert, Info, LoaderCircle, Trash2, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { createCollectionsApi } from "@/lib/admin/collections-client";
import type { MachineState } from "@/lib/admin/upload-machine";

/** 취소 결과를 상세 화면에 넘기는 쿼리 값(cancelled=deleted|pending). 응답에 삭제 결과가 없으면 넘기지 않는다. */
export function cancelledQuery(objectsDeleted: boolean | null): string {
  return objectsDeleted === null ? "" : `?cancelled=${objectsDeleted ? "deleted" : "pending"}`;
}

/**
 * '수집 취소'는 화면 안에서 한 번 더 묻는다(되돌릴 수 없고, 확인된 사진까지 모두 지운다). window.confirm은 쓰지 않는다.
 */
export function CancelCollectionControl({ state, onConfirm }: { state: MachineState; onConfirm: () => void }) {
  const [asking, setAsking] = useState(false);
  const titleId = useId();
  if (state.phase !== "uploading" && state.phase !== "finalizing") return null;
  if (!asking) {
    return (
      <Button type="button" variant="outline" onClick={() => setAsking(true)}>
        <X aria-hidden />
        수집 취소
      </Button>
    );
  }
  const total = state.slots.length;
  const verified = state.slots.filter((slot) => slot.state.kind === "verified").length;
  return (
    <div role="group" aria-labelledby={titleId} className="flex w-full flex-col gap-3 rounded-lg border border-red-300 bg-red-50 p-3">
      <p id={titleId} className="flex items-start gap-2 text-sm font-medium text-red-800">
        <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
        <span>
          {total}장 중 {verified}장이 확인됐어요. 취소하면 이 수집에 올린 사진을 모두 지우고, 되돌릴 수 없어요.
        </span>
      </p>
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          className="bg-red-700 text-white hover:bg-red-800"
          onClick={() => {
            setAsking(false);
            onConfirm();
          }}
        >
          <Trash2 aria-hidden />
          취소하고 사진 지우기
        </Button>
        {/* 확인 단계가 열리면 초점을 안전한 쪽('계속 올리기')으로 */}
        <Button type="button" variant="outline" autoFocus onClick={() => setAsking(false)}>
          계속 올리기
        </Button>
      </div>
    </div>
  );
}

/**
 * 취소된 수집의 안내. 삭제 결과는 취소 응답(objects_deleted)에서만 알 수 있어 쿼리로 넘겨받는다.
 * - deleted: 이 수집의 객체(현재·과거 시도 원본, 보기용 사진)가 하나도 남지 않음을 서버가 확인했다
 * - pending: 취소는 됐지만 남은 사진이 있거나 확인하지 못했다(나중에 정리) → 지금 다시 지우기
 * - 없음: 결과를 모른다(직접 연 취소 상세)
 */
export function CancelledNotice({ collectionId, result }: { collectionId: string; result: "deleted" | "pending" | null }) {
  const router = useRouter();
  const [retrying, setRetrying] = useState(false);
  const [failed, setFailed] = useState(false);

  async function retryDelete() {
    setRetrying(true);
    setFailed(false);
    const response = await createCollectionsApi().cancel(collectionId).catch(() => null);
    setRetrying(false);
    if (response?.ok && response.data.objects_deleted === true) router.replace(`/admin/collections/${collectionId}${cancelledQuery(true)}`);
    else setFailed(true);
  }

  const text =
    result === "deleted"
      ? "수집을 취소하고 이 수집에 올린 사진을 모두 지웠어요."
      : result === "pending"
        ? "수집을 취소했어요. 올린 사진이 아직 남아 있을 수 있어 나중에 자동으로 정리돼요."
        : "취소된 수집이에요. 사진은 볼 수 없어요.";
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-muted/40 p-6 text-center text-sm text-muted-foreground">
      <p role="status" className="flex items-start gap-2">
        <Info aria-hidden className="mt-0.5 size-4 shrink-0" />
        {text}
      </p>
      {result === "pending" ? (
        <Button type="button" variant="outline" size="sm" disabled={retrying} onClick={() => void retryDelete()}>
          {retrying ? <LoaderCircle aria-hidden className="animate-spin" /> : <Trash2 aria-hidden />}
          지금 다시 지우기
        </Button>
      ) : null}
      {failed ? (
        <p role="alert" className="text-sm font-medium text-red-700">
          아직 지우지 못했어요. 잠시 후 다시 눌러 주세요(그대로 두어도 나중에 정리돼요).
        </p>
      ) : null}
    </div>
  );
}
