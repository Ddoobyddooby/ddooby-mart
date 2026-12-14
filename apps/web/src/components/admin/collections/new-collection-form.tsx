"use client";

import { useEffect, useId, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Camera, CircleAlert, ImagePlus, LoaderCircle, X } from "lucide-react";

import { CancelCollectionControl, cancelledQuery } from "@/components/admin/collections/cancel-collection";
import { UploadNotice, UploadProgressSummary } from "@/components/admin/collections/upload-notice";
import { LocalPreview, UploadSlots } from "@/components/admin/collections/upload-slots";
import { useUploadController } from "@/components/admin/collections/use-upload-controller";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import type { Store } from "@/lib/admin/catalog";
import {
  COLLECTION_TYPES,
  COLLECTION_TYPE_HINTS,
  COLLECTION_TYPE_LABELS,
  FILE_ACCEPT,
  FILE_PROBLEM_MESSAGES,
  MAX_IMAGES,
  SELECTION_PROBLEM_MESSAGES,
  checkFile,
  checkSelection,
  formatBytes,
  type CollectionType,
} from "@/lib/admin/collections";
import { cn } from "@/lib/utils";

type Picked = { key: number; file: File };

/**
 * 새 수집: 유형·마트 → 사진 고르기(앨범 여러 장 또는 카메라로 한 장씩) → 올리기.
 * 브라우저 쪽 확인(15MB·10장·형식)은 안내용이고 최종 판정은 서버 verify. 원래 파일 이름은 보내지 않는다.
 * 올리는 동안 화면을 떠나면 수집은 '올리는 중'으로 남고 상세 화면에서 이어 올릴 수 있다.
 */
export function NewCollectionForm({ stores, storageOrigin, initialStoreId }: { stores: Store[]; storageOrigin: string | null; initialStoreId?: string }) {
  const router = useRouter();
  const [controller, state] = useUploadController(storageOrigin);
  const [type, setType] = useState<CollectionType | "">("");
  const [storeId, setStoreId] = useState(initialStoreId ?? "");
  const [picked, setPicked] = useState<Picked[]>([]);
  const [submitted, setSubmitted] = useState(false);
  const nextKey = useRef(0);
  const albumRef = useRef<HTMLInputElement>(null);
  const cameraRef = useRef<HTMLInputElement>(null);
  const formId = useId();

  const selecting = state.phase === "selecting" || state.phase === "creating";
  const creating = state.phase === "creating";

  // 수집이 만들어지면 주소를 상세로 바꿔 둔다: 새로 고침·이탈 뒤 돌아오면 상세의 이어 올리기로 이어진다
  useEffect(() => {
    if (state.collectionId && window.location.pathname === "/admin/collections/new") window.history.replaceState(null, "", `/admin/collections/${state.collectionId}`);
  }, [state.collectionId]);

  useEffect(() => {
    if (!state.collectionId) return;
    if (state.phase === "done") router.replace(`/admin/collections/${state.collectionId}?uploaded=1`);
    if (state.phase === "cancelled") router.replace(`/admin/collections/${state.collectionId}${cancelledQuery(state.objectsDeleted)}`);
  }, [state.phase, state.collectionId, state.objectsDeleted, router]);

  function addFiles(list: FileList | null) {
    if (!list) return;
    const added = Array.from(list, (file) => ({ key: (nextKey.current += 1), file }));
    setPicked((current) => [...current, ...added]);
  }

  const fileChecks = picked.map((entry) => checkFile({ name: entry.file.name, size: entry.file.size, type: entry.file.type }));
  const selection = checkSelection(picked.length);
  const typeError = submitted && !type ? "유형을 골라 주세요." : null;
  const storeError = submitted && !storeId ? "마트를 골라 주세요." : null;
  const filesError = submitted && !selection.ok ? SELECTION_PROBLEM_MESSAGES[selection.problem] : !selection.ok && selection.problem === "too_many" ? SELECTION_PROBLEM_MESSAGES.too_many : null;
  const filesInvalid = fileChecks.some((check) => !check.ok);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    setSubmitted(true);
    if (!type || !storeId || !selection.ok || filesInvalid) return;
    void controller.start({ collectionType: type, storeId, files: picked.map((entry) => entry.file) });
  }

  if (!selecting) {
    return (
      <div className="flex flex-col gap-4">
        <UploadNotice state={state} retryPath={state.collectionId ? `/admin/collections/${state.collectionId}` : "/admin/collections/new"} />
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
          {state.phase === "uploading" && state.slots.length > 0 && state.slots.every((slot) => slot.state.kind === "verified") ? (
            <Button type="button" onClick={() => void controller.finalize()}>
              {state.notice?.kind === "finalize_failed" ? "다시 완료하기" : "완료하기"}
            </Button>
          ) : null}
          <CancelCollectionControl state={state} onConfirm={() => void controller.cancel()} />
          {state.collectionId && state.phase === "stale" ? (
            <Button asChild variant="outline">
              <Link href={`/admin/collections/${state.collectionId}`}>수집 보기</Link>
            </Button>
          ) : null}
        </div>
      </div>
    );
  }

  return (
    <form id={formId} onSubmit={submit} noValidate aria-busy={creating} className="flex flex-col gap-5 rounded-xl border bg-surface p-4 sm:p-6">
      <UploadNotice state={state} retryPath="/admin/collections/new" />

      <fieldset className="flex flex-col gap-2" aria-describedby={typeError ? `${formId}-type-error` : undefined}>
        <legend className="mb-1 text-sm font-semibold">유형</legend>
        <div className="grid gap-2 sm:grid-cols-3">
          {COLLECTION_TYPES.map((value) => (
            <label
              key={value}
              className={cn(
                "flex min-h-11 cursor-pointer flex-col gap-0.5 rounded-lg border p-3 has-[:checked]:border-primary has-[:checked]:bg-accent has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring",
              )}
            >
              <span className="flex items-center gap-2 font-bold">
                <input type="radio" name="collection_type" value={value} checked={type === value} onChange={() => setType(value)} disabled={creating} className="size-4 accent-primary" />
                {COLLECTION_TYPE_LABELS[value]}
              </span>
              <span className="text-xs text-muted-foreground">{COLLECTION_TYPE_HINTS[value]}</span>
            </label>
          ))}
        </div>
        {typeError ? (
          <p id={`${formId}-type-error`} className="text-sm font-medium text-red-700">
            {typeError}
          </p>
        ) : null}
      </fieldset>

      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${formId}-store`}>마트</Label>
        <NativeSelect
          id={`${formId}-store`}
          value={storeId}
          onChange={(event) => setStoreId(event.currentTarget.value)}
          disabled={creating}
          aria-invalid={storeError ? true : undefined}
          aria-describedby={storeError ? `${formId}-store-error` : undefined}
        >
          <option value="">마트 선택</option>
          {stores.map((store) => (
            <option key={store.id} value={store.id}>
              {store.name} ({store.regionCode})
            </option>
          ))}
        </NativeSelect>
        {storeError ? (
          <p id={`${formId}-store-error`} className="text-sm font-medium text-red-700">
            {storeError}
          </p>
        ) : null}
      </div>

      <fieldset className="flex flex-col gap-2" aria-describedby={`${formId}-files-hint${filesError ? ` ${formId}-files-error` : ""}`}>
        <legend className="mb-1 text-sm font-semibold">사진</legend>
        <p id={`${formId}-files-hint`} className="text-sm text-muted-foreground">
          JPEG·PNG·WebP·HEIC, 장당 15MB까지, 한 번에 {MAX_IMAGES}장까지. 원래 파일 이름은 서버에 보내지 않아요.
        </p>
        <div className="flex flex-wrap gap-2">
          {/* 버튼이 파일 선택 창을 연다. 입력 자체는 접근성 트리에서 뺀다(hidden) */}
          <input ref={albumRef} type="file" accept={FILE_ACCEPT} multiple hidden onChange={(event) => { addFiles(event.currentTarget.files); event.currentTarget.value = ""; }} />
          <input ref={cameraRef} type="file" accept="image/*" capture="environment" hidden onChange={(event) => { addFiles(event.currentTarget.files); event.currentTarget.value = ""; }} />
          <Button type="button" variant="outline" onClick={() => albumRef.current?.click()} disabled={creating}>
            <ImagePlus aria-hidden />
            사진 고르기
          </Button>
          <Button type="button" variant="outline" onClick={() => cameraRef.current?.click()} disabled={creating}>
            <Camera aria-hidden />
            카메라로 찍기
          </Button>
        </div>
        {filesError ? (
          <p id={`${formId}-files-error`} className="text-sm font-medium text-red-700">
            {filesError}
          </p>
        ) : null}
        {picked.length > 0 ? (
          <ol className="grid gap-2 sm:grid-cols-2" aria-label="고른 사진">
            {picked.map((entry, index) => {
              const check = fileChecks[index]!;
              return (
                <li key={entry.key} className={cn("flex items-center gap-3 rounded-lg border p-2", !check.ok && "border-red-300")}>
                  <span className="size-14 shrink-0 overflow-hidden rounded-md border">
                    <LocalPreview file={entry.file} alt={`${index + 1}번 사진 미리보기`} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-bold">
                      {index + 1}번 <span className="font-normal text-muted-foreground">({formatBytes(entry.file.size)})</span>
                    </span>
                    {!check.ok ? (
                      <span className="mt-0.5 flex items-start gap-1 text-xs font-medium text-red-700">
                        <CircleAlert aria-hidden className="size-3.5 shrink-0" />
                        {FILE_PROBLEM_MESSAGES[check.problem]}
                      </span>
                    ) : null}
                  </span>
                  <Button
                    type="button"
                    size="icon"
                    variant="ghost"
                    aria-label={`${index + 1}번 사진 빼기`}
                    disabled={creating}
                    onClick={() => setPicked((current) => current.filter((item) => item.key !== entry.key))}
                  >
                    <X aria-hidden />
                  </Button>
                </li>
              );
            })}
          </ol>
        ) : null}
      </fieldset>

      <Button type="submit" size="lg" disabled={creating}>
        {creating ? (
          <>
            <LoaderCircle aria-hidden className="animate-spin" />
            준비하는 중…
          </>
        ) : (
          `올리기${picked.length ? ` (${picked.length}장)` : ""}`
        )}
      </Button>
    </form>
  );
}
