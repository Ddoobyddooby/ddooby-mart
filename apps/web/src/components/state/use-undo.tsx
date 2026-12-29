"use client";

import { useEffect, useRef, useState } from "react";
import type { Outcome } from "@/lib/consumer/list-store";

/** removed: 이름 뒤에 붙는 말("삭제됨"). full: 자리가 차서 되돌리지 못할 때 */
export type UndoTexts = { removed: string; removeFailed: string; full: string };

/**
 * 이 기기에 둔 목록에서 하나를 빼고 그 자리에서 되돌리기(장바구니·관심 목록). 뺀 자리에 되돌리기 줄을 두어 긴 목록에서도 바로 보이게 한다.
 * `buttonId`는 항목의 빼기 단추 id다. 되돌리면 그 단추로 초점을 옮긴다.
 */
export function useUndo<T extends { name: string }>({
  items,
  idOf,
  buttonId,
  remove: removeItem,
  restore,
  texts,
}: {
  items: readonly T[];
  idOf: (item: T) => string;
  buttonId: (id: string) => string;
  remove: (item: T) => Promise<Outcome>;
  restore: (item: T) => Promise<Outcome>;
  texts: UndoTexts;
}) {
  const [removed, setRemoved] = useState<T | null>(null);
  const [spoken, setSpoken] = useState("");
  const [failure, setFailure] = useState<string | null>(null);
  const undoRef = useRef<HTMLButtonElement>(null);
  // 되돌린 줄은 저장소가 바뀐 뒤에 그려진다
  const refocus = useRef<string | null>(null);

  useEffect(() => {
    if (removed) undoRef.current?.focus({ preventScroll: true });
  }, [removed]);
  useEffect(() => {
    if (!refocus.current) return;
    const button = document.getElementById(refocus.current);
    if (!button) return;
    refocus.current = null;
    button.focus({ preventScroll: true });
  }, [items]);

  const remove = async (item: T) => {
    setFailure(null);
    setRemoved(item);
    setSpoken(`${item.name} ${texts.removed}`);
    if ((await removeItem(item)) !== "failed") return;
    setRemoved(null);
    setSpoken("");
    setFailure(texts.removeFailed);
  };
  const undo = async (item: T) => {
    setFailure(null);
    refocus.current = buttonId(idOf(item));
    const outcome = await restore(item);
    if (outcome === "done" || outcome === "same") {
      setRemoved(null);
      setSpoken(`${item.name} 되돌림`);
      return;
    }
    refocus.current = null;
    setFailure(outcome === "full" ? texts.full : "되돌리지 못했어요. 다시 눌러 주세요.");
  };

  // 다른 탭에서 다시 넣었으면 되돌릴 것이 없다
  const gone = removed && !items.some((i) => idOf(i) === idOf(removed)) ? removed : null;
  const undoRow = gone ? (
    <li key="undo" className="my-2 flex min-h-14 items-center justify-between gap-x-3 rounded-xl bg-foreground px-3.5 text-[15px] text-white">
      <span className="min-w-0 [overflow-wrap:anywhere]">
        {gone.name} {texts.removed}
      </span>
      <button ref={undoRef} type="button" onClick={() => void undo(gone)} className="min-h-11 shrink-0 rounded-lg px-1 font-bold text-[#91f3ca] focus-visible:outline-[#91f3ca]">
        되돌리기
      </button>
    </li>
  ) : null;
  return { gone, undoRow, spoken, failure, setSpoken, setFailure, remove };
}
