"use client";

import { useEffect, useMemo, useReducer, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { CircleAlert, Eraser, Info, LoaderCircle, Plus, RefreshCw, Save, Trash2, Undo2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { contentHref } from "@/lib/admin/collections";
import { createCollectionsApi, createRedactionApi } from "@/lib/admin/collections-client";
import type { AdminCollectionImage, CollectionType } from "@/lib/admin/collections-types";
import { classifyRedactionFailure, buildPutBody, DELETE_CONFIRM_RECEIPT, isDirty, REDACTION_GUIDE } from "@/lib/admin/redaction";
import { editorReducer, initialEditorState, saveBlocker } from "@/lib/admin/redaction-editor-state";
import { boxFromPoints, boxStyle, DEFAULT_BOX, nudgeBox, resizeBox, toNormalized, type Box, type Point } from "@/lib/admin/redaction-geometry";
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
  onClose,
}: {
  collectionId: string;
  collectionType: CollectionType;
  image: AdminCollectionImage;
  onImageChange: (image: AdminCollectionImage) => void;
  onClose: () => void;
}) {
  const [state, dispatch] = useReducer(editorReducer, image.redaction ?? null, initialEditorState);
  const redactionApi = useMemo(() => createRedactionApi(), []);
  const collectionsApi = useMemo(() => createCollectionsApi(), []);
  const surface = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<{ start: Point; current: Point; pointerId: number } | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [confirmingRemove, setConfirmingRemove] = useState(false);
  const [reloading, setReloading] = useState(false);

  const display = contentHref(collectionId, image.id, "display");
  const dirty = isDirty(state.boxes, state.noPii, state.saved);
  const blocker = saveBlocker(state);
  const busy = state.phase === "saving" || state.phase === "deleting";

  // 저장 안 한 상자가 있으면 이탈 경고(새로고침·탭 닫기·주소 이동)
  useEffect(() => {
    if (!dirty && !busy) return;
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty, busy]);

  const point = (event: PointerEvent): Point | null => {
    const el = surface.current;
    return el ? toNormalized(event.clientX, event.clientY, el.getBoundingClientRect()) : null;
  };

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (state.phase !== "editing" || (event.pointerType === "mouse" && event.button !== 0)) return;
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
    if (!box || state.phase !== "editing") return;
    if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      dispatch({ type: "remove", index });
      setSelected(null);
      return;
    }
    const delta: Record<string, [number, number]> = { ArrowLeft: [-STEP, 0], ArrowRight: [STEP, 0], ArrowUp: [0, -STEP], ArrowDown: [0, STEP] };
    const move = delta[event.key];
    if (!move) return;
    event.preventDefault();
    // Shift+화살표 = 크기, 화살표 = 위치
    dispatch({ type: "replace", index, box: event.shiftKey ? resizeBox(box, move[0], move[1]) : nudgeBox(box, move[0], move[1]) });
  };

  const save = async () => {
    const built = buildPutBody(state.boxes, state.noPii, state.saved?.id ?? null);
    if (!built.ok || state.phase !== "editing") return;
    dispatch({ type: "saveStart" });
    const result = await redactionApi.putRedaction(collectionId, image.id, built.body);
    if (!result.ok) return dispatch({ type: "failed", failure: classifyRedactionFailure(result.status, result.error) });
    if (!result.data.redaction) return dispatch({ type: "failed", failure: { kind: "unknown", message: "저장 결과를 확인하지 못했어요. 현재 상태를 다시 불러와 확인해 주세요." } });
    onImageChange(result.data);
    dispatch({ type: "saved", redaction: result.data.redaction });
  };

  const remove = async () => {
    const base = state.saved?.id;
    if (!base || state.phase !== "editing") return;
    setConfirmingRemove(false);
    dispatch({ type: "deleteStart" });
    const result = await redactionApi.deleteRedaction(collectionId, image.id, base);
    if (!result.ok) return dispatch({ type: "failed", failure: classifyRedactionFailure(result.status, result.error) });
    onImageChange(result.data);
    dispatch({ type: "removed" });
  };

  /** 사용자가 고른 다시 불러오기: 서버의 현재 상태로 바꾸고, 화면의 미저장 상자는 버린다. */
  const reload = async () => {
    setReloading(true);
    const result = await collectionsApi.get(collectionId);
    setReloading(false);
    const fresh = result.ok ? result.data.images?.find((item) => item.id === image.id) : undefined;
    if (!fresh) return dispatch({ type: "failed", failure: { kind: "conflict", message: "현재 상태를 불러오지 못했어요. 잠시 뒤 다시 불러오기를 눌러 주세요." } });
    onImageChange(fresh);
    dispatch({ type: "reloaded", redaction: fresh.redaction ?? null });
  };

  if (!display) return null;
  const conflict = state.phase === "conflict";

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
          <img src={display} alt={`${image.position}번 사진 (가릴 곳을 끌어서 표시)`} draggable={false} className="block h-auto max-h-[70vh] w-auto max-w-full" />
          <div
            className={cn("absolute inset-0 cursor-crosshair", state.phase !== "editing" && "cursor-not-allowed")}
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

      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="outline" size="sm" disabled={state.phase !== "editing" || state.boxes.length >= 50} onClick={() => dispatch({ type: "add", box: DEFAULT_BOX })}>
          <Plus aria-hidden />
          가운데에 상자 추가
        </Button>
        <Button type="button" variant="outline" size="sm" disabled={state.phase !== "editing" || state.boxes.length === 0} onClick={() => dispatch({ type: "clear" })}>
          <Eraser aria-hidden />
          전체 지우기
        </Button>
        <span className="text-sm text-muted-foreground">상자 {state.boxes.length}/50개</span>
      </div>

      {state.boxes.length > 0 ? (
        <ol aria-label="가림 상자 목록" className="flex flex-col gap-1">
          {state.boxes.map((box, index) => (
            <li
              key={index}
              tabIndex={0}
              onFocus={() => setSelected(index)}
              onBlur={() => setSelected((current) => (current === index ? null : current))}
              onKeyDown={(event) => onBoxKey(event, index)}
              className="flex items-center justify-between gap-2 rounded-md border bg-surface px-2 py-1 text-sm outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
            >
              <span>
                {index + 1}번 상자 <span className="text-muted-foreground">(화살표: 이동, Shift+화살표: 크기, Delete: 삭제)</span>
                <span className="sr-only">
                  가로 {Math.round(box.x * 100)}퍼센트 위치, 폭 {Math.round(box.width * 100)}퍼센트
                </span>
              </span>
              <Button type="button" variant="ghost" size="sm" disabled={state.phase !== "editing"} aria-label={`${index + 1}번 상자 삭제`} onClick={() => dispatch({ type: "remove", index })}>
                <Trash2 aria-hidden />
                삭제
              </Button>
            </li>
          ))}
        </ol>
      ) : (
        <p className="text-sm text-muted-foreground">사진 위를 끌어서 가릴 곳에 상자를 그려 주세요. 가릴 정보가 없으면 아래 확인을 켜 주세요.</p>
      )}

      <label className={cn("flex items-start gap-2 text-sm", (state.boxes.length > 0 || state.phase !== "editing") && "opacity-60")}>
        <input
          type="checkbox"
          className="mt-0.5 size-4"
          checked={state.noPii}
          disabled={state.boxes.length > 0 || state.phase !== "editing"}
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
          {conflict ? (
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
        <Button type="button" disabled={blocker !== null} onClick={() => void save()}>
          {state.phase === "saving" ? <LoaderCircle aria-hidden className="animate-spin" /> : <Save aria-hidden />}
          {state.phase === "saving" ? "저장하는 중…" : "저장하고 가린 본 보기"}
        </Button>
        {state.saved && !confirmingRemove ? (
          <Button type="button" variant="outline" disabled={state.phase !== "editing"} onClick={() => setConfirmingRemove(true)}>
            <Undo2 aria-hidden />
            가림 해제
          </Button>
        ) : null}
        <Button type="button" variant="ghost" disabled={busy || conflict} onClick={onClose}>
          닫기
        </Button>
        {blocker === "need_confirm" ? <span className="text-sm text-muted-foreground">상자를 그리거나 ‘가릴 정보 없음’을 확인해 주세요.</span> : null}
      </div>

      {confirmingRemove ? (
        <div role="group" aria-label="가림 해제 확인" className="flex flex-col gap-2 rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-800">
          <p>{collectionType === "RECEIPT" ? DELETE_CONFIRM_RECEIPT : "가림을 해제하면 가린 본이 사라지고 원래 보기용 사진이 쓰여요."}</p>
          <div className="flex gap-2">
            <Button type="button" className="bg-red-700 text-white hover:bg-red-800" onClick={() => void remove()}>
              가림 해제하기
            </Button>
            <Button type="button" variant="outline" autoFocus onClick={() => setConfirmingRemove(false)}>
              그대로 두기
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
