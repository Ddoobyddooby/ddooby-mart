"use client";

import { useEffect, useMemo, useReducer, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { CircleAlert, Eraser, Info, LoaderCircle, Plus, RefreshCw, Save, Trash2, Undo2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { contentHref } from "@/lib/admin/collections";
import { createCollectionsApi, createRedactionApi } from "@/lib/admin/collections-client";
import type { AdminCollectionImage, CollectionType } from "@/lib/admin/collections-types";
import { DELETE_CONFIRM_RECEIPT, isDirty, REDACTION_GUIDE } from "@/lib/admin/redaction";
import { performReload, performRemove, performSave, type EditorContext } from "@/lib/admin/redaction-editor-actions";
import { editorReducer, initialEditorState, saveBlocker } from "@/lib/admin/redaction-editor-state";
import { boxFromPoints, boxStyle, DEFAULT_BOX, describeBox, focusAfterRemove, nudgeBox, resizeBox, toNormalized, type Box, type Point } from "@/lib/admin/redaction-geometry";
import { cn } from "@/lib/utils";

const STEP = 0.01;

/**
 * 영수증 가림 편집기. 보기용 이미지(display) 위에 상자를 그린다(마우스·터치·펜 / 키보드).
 * - 좌표는 이미지 표시 크기 기준 0~1(렌더 크기·화면 배율·스크롤과 무관)
 * - 저장하면 서버가 만든 가린 본(variant=redacted)을 바로 보여 준다(서버 결과가 기준)
 * - 409 redaction_mismatch는 자동 재시도·덮어쓰기 없이 멈추고, 사용자가 현재 상태를 다시 불러온다
 * - 상자·이미지는 로그·URL·localStorage에 남기지 않는다
 */
export function RedactionEditor({
  collectionId,
  collectionType,
  image,
  onImageChange,
  onRequestClose,
  onStatus,
}: {
  collectionId: string;
  collectionType: CollectionType;
  image: AdminCollectionImage;
  onImageChange: (image: AdminCollectionImage) => void;
  /** 닫기 요청. 저장 안 한 변경 확인·진행 중 잠금은 상위(갤러리)가 정한다 */
  onRequestClose: () => void;
  /** 저장 안 한 변경(dirty)·진행 중(busy)을 상위에 알린다 */
  onStatus: (status: { dirty: boolean; busy: boolean }) => void;
}) {
  const [state, dispatch] = useReducer(editorReducer, image.redaction ?? null, (saved) => initialEditorState(saved, "loading"));
  const redactionApi = useMemo(() => createRedactionApi(), []);
  const collectionsApi = useMemo(() => createCollectionsApi(), []);
  const surface = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<{ start: Point; current: Point; pointerId: number } | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [live, setLive] = useState("");
  const rows = useRef<(HTMLLIElement | null)[]>([]);
  const addButton = useRef<HTMLButtonElement>(null);
  const pendingFocus = useRef<number | "add" | null>(null);

  const display = contentHref(collectionId, image.id, "display");
  const dirty = isDirty(state.boxes, state.noPii, state.saved);
  const blocker = saveBlocker(state);
  const reloading = state.phase === "reloading";
  const busy = state.phase === "saving" || state.phase === "deleting" || reloading;
  const ready = state.image === "ready";

  const ctx: EditorContext = useMemo(
    () => ({ redactionApi, collectionsApi, collectionId, imageId: image.id, dispatch, onImage: onImageChange }),
    [redactionApi, collectionsApi, collectionId, image.id, onImageChange],
  );

  // 저장 안 한 변경·진행 중 여부를 상위에 알린다(사진 전환·이동 보호는 상위가 한다)
  useEffect(() => {
    onStatus({ dirty, busy });
  }, [dirty, busy, onStatus]);

  // 삭제 뒤 초점 이동(상자 목록 줄이 사라지면 키보드 초점이 문서 처음으로 튀지 않게)
  useEffect(() => {
    const target = pendingFocus.current;
    if (target === null) return;
    pendingFocus.current = null;
    if (target === "add") addButton.current?.focus();
    else rows.current[target]?.focus();
  }, [state.boxes.length]);

  const removeAt = (index: number) => {
    pendingFocus.current = focusAfterRemove(index, state.boxes.length - 1) ?? "add";
    dispatch({ type: "remove", index });
    setLive(`${index + 1}번 상자를 삭제했어요. 상자 ${state.boxes.length - 1}개`);
  };

  const editable = state.phase === "editing" && ready;

  const point = (event: PointerEvent): Point | null => {
    const el = surface.current;
    return el ? toNormalized(event.clientX, event.clientY, el.getBoundingClientRect()) : null;
  };

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (!editable || (event.pointerType === "mouse" && event.button !== 0)) return;
    const p = point(event);
    if (!p) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    setDrag({ start: p, current: p, pointerId: event.pointerId });
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag || drag.pointerId !== event.pointerId) return;
    const p = point(event);
    if (p) setDrag({ ...drag, current: p });
  };
  const onPointerUp = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag || drag.pointerId !== event.pointerId) return;
    const p = point(event) ?? drag.current;
    dispatch({ type: "add", box: boxFromPoints(drag.start, p) });
    setDrag(null);
  };
  const onPointerCancel = () => setDrag(null);

  const draft: Box | null = drag ? boxFromPoints(drag.start, drag.current) : null;

  const onBoxKey = (event: KeyboardEvent<HTMLLIElement>, index: number) => {
    const box = state.boxes[index];
    if (!box || !editable) return;
    if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      removeAt(index);
      return;
    }
    const delta: Record<string, [number, number]> = { ArrowLeft: [-STEP, 0], ArrowRight: [STEP, 0], ArrowUp: [0, -STEP], ArrowDown: [0, STEP] };
    const move = delta[event.key];
    if (!move) return;
    event.preventDefault();
    // Shift+화살표 = 크기, 화살표 = 위치
    const next = event.shiftKey ? resizeBox(box, move[0], move[1]) : nudgeBox(box, move[0], move[1]);
    dispatch({ type: "replace", index, box: next });
    setLive(`${index + 1}번 상자: ${describeBox(next)}`);
  };

  const reload = () => performReload(state, ctx);

  if (!display) return null;
  const conflict = state.phase === "conflict" || (reloading && state.reloadFrom === "conflict");
  const canReload = conflict || reloading || state.failure?.kind === "uncertain";

  return (
    <div className="flex flex-col gap-3" aria-busy={busy}>
      <details className="rounded-lg border bg-muted/40 p-3 text-sm" open>
        <summary className="cursor-pointer font-semibold">무엇을 가리나요?</summary>
        <p className="mt-2">
          <strong>가릴 것:</strong> {REDACTION_GUIDE.hide}
        </p>
        <p className="mt-1">
          <strong>남길 것:</strong> {REDACTION_GUIDE.keep}
        </p>
      </details>

      <div className="flex justify-center rounded-lg border bg-muted p-2">
        <div ref={surface} className="relative inline-block max-w-full touch-none select-none">
          {/* eslint-disable-next-line @next/next/no-img-element -- 관리자 전용 이미지(같은 출처 프록시, no-store)는 next/image 최적화·캐시를 거치지 않는다 */}
          <img
            key={loadAttempt}
            ref={(el) => {
              // 하이드레이션 전에 이미 끝난 로드(캐시)도 놓치지 않는다
              if (el?.complete) dispatch(el.naturalWidth > 0 && el.naturalHeight > 0 ? { type: "imageLoaded" } : { type: "imageFailed" });
            }}
            src={display}
            alt={`${image.position}번 사진 (가릴 곳을 끌어서 표시)`}
            draggable={false}
            onLoad={(event) => dispatch(event.currentTarget.naturalWidth > 0 && event.currentTarget.naturalHeight > 0 ? { type: "imageLoaded" } : { type: "imageFailed" })}
            onError={() => dispatch({ type: "imageFailed" })}
            className={cn("block h-auto max-h-[70vh] w-auto max-w-full", !ready && "min-h-40 min-w-40 opacity-60")}
          />
          <div
            className={cn("absolute inset-0 cursor-crosshair", !editable && "cursor-not-allowed")}
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerCancel={onPointerCancel}
            data-testid="redaction-surface"
          >
            {state.boxes.map((box, index) => (
              <div
                // 목록 순서가 곧 번호라 index 키를 쓴다(상자에는 id가 없다)
                key={index}
                style={boxStyle(box)}
                className={cn("pointer-events-none absolute border-2 border-red-600 bg-black/70", selected === index && "ring-4 ring-ring")}
              >
                <span className="absolute -top-0.5 -left-0.5 rounded-br bg-red-600 px-1 text-xs font-bold text-white">{index + 1}</span>
              </div>
            ))}
            {draft ? <div style={boxStyle(draft)} className="pointer-events-none absolute border-2 border-dashed border-red-600 bg-red-600/30" /> : null}
          </div>
        </div>
      </div>

      {state.image === "loading" ? (
        <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
          <LoaderCircle aria-hidden className="size-4 animate-spin" />
          사진을 불러오는 중이에요. 사진이 보이면 가릴 수 있어요.
        </p>
      ) : null}
      {state.image === "failed" ? (
        <div role="alert" className="flex flex-col gap-2 rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-800">
          <p className="flex items-start gap-2">
            <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
            <span>사진을 불러오지 못했어요. 사진을 볼 수 없으면 가릴 수도, 확인할 수도 없어요.</span>
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="self-start"
            onClick={() => {
              dispatch({ type: "imageRetry" });
              setLoadAttempt((n) => n + 1);
            }}
          >
            <RefreshCw aria-hidden />
            사진 다시 불러오기
          </Button>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <Button ref={addButton} type="button" variant="outline" size="sm" disabled={!editable || state.boxes.length >= 50} onClick={() => dispatch({ type: "add", box: DEFAULT_BOX })}>
          <Plus aria-hidden />
          가운데에 상자 추가
        </Button>
        <Button type="button" variant="outline" size="sm" disabled={!editable || state.boxes.length === 0} onClick={() => dispatch({ type: "clear" })}>
          <Eraser aria-hidden />
          전체 지우기
        </Button>
        <span className="text-sm text-muted-foreground">상자 {state.boxes.length}/50개</span>
      </div>
      {/* 키보드·낭독 사용자에게 변경 결과를 알려 준다 */}
      <p aria-live="polite" className="sr-only">
        {live}
      </p>

      {state.boxes.length > 0 ? (
        <ol aria-label="가림 상자 목록" className="flex flex-col gap-1">
          {state.boxes.map((box, index) => (
            <li
              key={index}
              ref={(el) => {
                rows.current[index] = el;
              }}
              tabIndex={0}
              onFocus={() => setSelected(index)}
              onBlur={() => setSelected((current) => (current === index ? null : current))}
              onKeyDown={(event) => onBoxKey(event, index)}
              aria-describedby={`box-help-${image.id}`}
              className="flex items-center justify-between gap-2 rounded-md border bg-surface px-2 py-1 text-sm outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
            >
              <span>
                {index + 1}번 상자 <span className="text-muted-foreground">(가로 {Math.round(box.x * 100)}%·세로 {Math.round(box.y * 100)}%, 폭 {Math.round(box.width * 100)}%·높이 {Math.round(box.height * 100)}%)</span>
                <span className="sr-only">{describeBox(box)}</span>
              </span>
              <Button type="button" variant="ghost" size="sm" disabled={!editable} aria-label={`${index + 1}번 상자 삭제`} onClick={() => removeAt(index)}>
                <Trash2 aria-hidden />
                삭제
              </Button>
            </li>
          ))}
        </ol>
      ) : (
        <p className="text-sm text-muted-foreground">사진 위를 끌어서 가릴 곳에 상자를 그려 주세요. 가릴 정보가 없으면 아래 확인을 켜 주세요.</p>
      )}
      {state.boxes.length > 0 ? (
        <p id={`box-help-${image.id}`} className="text-xs text-muted-foreground">
          상자 줄에서 화살표: 위치 이동, Shift+화살표: 크기(오른쪽·아래 모서리), Delete: 삭제
        </p>
      ) : null}

      <label className={cn("flex items-start gap-2 text-sm", (state.boxes.length > 0 || !editable) && "opacity-60")}>
        <input
          type="checkbox"
          className="mt-0.5 size-4"
          checked={state.noPii}
          disabled={state.boxes.length > 0 || !editable}
          onChange={(event) => dispatch({ type: "noPii", value: event.target.checked })}
        />
        <span>이 사진에 가릴 정보가 없음을 확인했어요{state.boxes.length > 0 ? " (상자가 있으면 켤 수 없어요)" : ""}</span>
      </label>

      {state.failure ? (
        <div role="alert" className="flex flex-col gap-2 rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-800">
          <p className="flex items-start gap-2">
            <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
            <span>{state.failure.message}</span>
          </p>
          {canReload ? (
            <Button type="button" variant="outline" size="sm" className="self-start" disabled={reloading} onClick={() => void reload()}>
              {reloading ? <LoaderCircle aria-hidden className="animate-spin" /> : <RefreshCw aria-hidden />}
              현재 상태 다시 불러오기
            </Button>
          ) : null}
        </div>
      ) : null}
      {state.notice ? (
        <p role="status" className="flex items-center gap-2 rounded-lg border bg-accent p-3 text-sm font-medium">
          <Info aria-hidden className="size-4 text-primary" />
          {state.notice === "saved" ? "저장했어요. 아래 가린 본을 보고 가릴 곳이 모두 검게 칠해졌는지 확인해 주세요." : null}
          {state.notice === "removed" ? (collectionType === "RECEIPT" ? "가림을 해제했어요. 이 영수증은 다시 ‘가림 필요’ 상태예요." : "가림을 해제했어요.") : null}
          {state.notice === "reloaded" ? "서버의 현재 상태를 불러왔어요." : null}
        </p>
      ) : null}
      {dirty && !busy && !conflict ? <p className="text-sm text-amber-800">저장하지 않은 변경이 있어요.</p> : null}

      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" disabled={blocker !== null} onClick={() => void performSave(state, ctx)}>
          {state.phase === "saving" ? <LoaderCircle aria-hidden className="animate-spin" /> : <Save aria-hidden />}
          {state.phase === "saving" ? "저장하는 중…" : "저장하고 가린 본 보기"}
        </Button>
        {state.saved && state.removing === null ? (
          <Button type="button" variant="outline" disabled={state.phase !== "editing"} onClick={() => dispatch({ type: "askRemove" })}>
            <Undo2 aria-hidden />
            가림 해제
          </Button>
        ) : null}
        <Button type="button" variant="ghost" disabled={busy} onClick={onRequestClose}>
          닫기
        </Button>
        {blocker === "need_confirm" ? <span className="text-sm text-muted-foreground">상자를 그리거나 ‘가릴 정보 없음’을 확인해 주세요.</span> : null}
        {blocker === "invalid_box" ? <span className="text-sm text-red-800">저장할 수 없는 상자가 있어요. 전체 지우기 뒤 다시 그려 주세요.</span> : null}
        {blocker === "too_many" ? <span className="text-sm text-red-800">상자는 50개까지예요.</span> : null}
      </div>

      {state.removing !== null ? (
        <div role="group" aria-label="가림 해제 확인" className="flex flex-col gap-2 rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-800">
          <p>{collectionType === "RECEIPT" ? DELETE_CONFIRM_RECEIPT : "가림을 해제하면 가린 본이 사라지고 원래 보기용 사진이 쓰여요."}</p>
          <div className="flex gap-2">
            <Button type="button" className="bg-red-700 text-white hover:bg-red-800" onClick={() => void performRemove(state, ctx)}>
              가림 해제하기
            </Button>
            <Button type="button" variant="outline" autoFocus onClick={() => dispatch({ type: "cancelRemove" })}>
              그대로 두기
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
