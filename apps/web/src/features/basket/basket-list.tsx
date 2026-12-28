"use client";

import { Minus, Plus, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { CategoryArt, tileColor } from "@/components/icons";
import { BASKET_MAX, QUANTITY_MAX, type BasketItem } from "@/lib/consumer/basket";
import { PROBLEMS, type ItemStatus } from "@/lib/consumer/basket-comparison";
import { basket } from "@/lib/consumer/basket-store";
import { cn } from "@/lib/utils";

const ROUND = "grid size-11 shrink-0 place-items-center rounded-[10px] text-primary hover:bg-accent aria-disabled:cursor-default aria-disabled:opacity-40 aria-disabled:hover:bg-transparent";
const removeId = (id: string) => `basket-remove-${id}`;

/**
 * 담은 상품과 수량(온라인·오프라인 화면이 함께 쓴다). 지운 자리에 되돌리기를 두어 긴 목록에서도 바로 보이게 한다.
 * `statuses`는 서버가 마지막으로 알려 준 상품 상태다. 모르면 비워 둔다.
 */
export function BasketList({ items, statuses, action }: { items: BasketItem[]; statuses?: ReadonlyMap<string, ItemStatus>; action?: React.ReactNode }) {
  const [removed, setRemoved] = useState<BasketItem | null>(null);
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
    const button = document.getElementById(removeId(refocus.current));
    if (!button) return;
    refocus.current = null;
    button.focus({ preventScroll: true });
  }, [items]);

  const change = async (item: BasketItem, by: 1 | -1) => {
    const next = item.quantity + by;
    if (next < 1 || next > QUANTITY_MAX) return;
    setFailure(null);
    setSpoken(`${item.name} ${next}개`);
    if ((await basket.dispatch({ type: "change", product_id: item.product_id, by })) === "failed") setFailure("수량을 저장하지 못했어요. 다시 눌러 주세요.");
  };
  const remove = async (item: BasketItem) => {
    setFailure(null);
    setRemoved(item);
    setSpoken(`${item.name} 삭제됨`);
    if ((await basket.dispatch({ type: "remove", product_id: item.product_id })) !== "failed") return;
    setRemoved(null);
    setSpoken("");
    setFailure("상품을 지우지 못했어요. 다시 눌러 주세요.");
  };
  const undo = async (item: BasketItem) => {
    setFailure(null);
    refocus.current = item.product_id;
    const outcome = await basket.dispatch({ type: "restore", item });
    if (outcome === "done" || outcome === "same") {
      setRemoved(null);
      setSpoken(`${item.name} 되돌림`);
      return;
    }
    refocus.current = null;
    setFailure(outcome === "full" ? `${BASKET_MAX}종이 차서 되돌릴 수 없어요.` : "되돌리지 못했어요. 다시 눌러 주세요.");
  };

  // 다른 탭에서 다시 담았으면 되돌릴 것이 없다
  const gone = removed && !items.some((i) => i.product_id === removed.product_id) ? removed : null;
  const at = gone ? items.filter((i) => i.position < gone.position).length : -1;
  const undoRow = gone ? (
    <li key="undo" className="my-2 flex min-h-14 items-center justify-between gap-x-3 rounded-xl bg-foreground px-3.5 text-[15px] text-white">
      <span className="min-w-0 [overflow-wrap:anywhere]">{gone.name} 삭제됨</span>
      <button ref={undoRef} type="button" onClick={() => void undo(gone)} className="min-h-11 shrink-0 rounded-lg px-1 font-bold text-[#91f3ca] focus-visible:outline-[#91f3ca]">
        되돌리기
      </button>
    </li>
  ) : null;
  const rows = items.map((item) => <Row key={item.product_id} item={item} status={statuses?.get(item.product_id)} onChange={change} onRemove={remove} />);
  if (undoRow) rows.splice(at, 0, undoRow);

  return (
    <>
      <p role="status" className="sr-only">
        {spoken}
      </p>
      {items.length > 0 ? (
        <div className="flex min-h-11 items-center justify-between gap-x-3 border-b-2 border-primary pb-1">
          <h2 id="basket-items" className="text-xl font-extrabold">
            담은 상품
          </h2>
          {action}
        </div>
      ) : null}
      {failure ? (
        <p role="alert" className="mt-2.5 text-sm font-semibold text-[#85450b]">
          {failure}
        </p>
      ) : null}
      {rows.length > 0 ? <ul aria-label="담은 상품">{rows}</ul> : null}
    </>
  );
}

function Row({
  item,
  status,
  onChange,
  onRemove,
}: {
  item: BasketItem;
  status?: ItemStatus;
  onChange: (item: BasketItem, by: 1 | -1) => void;
  onRemove: (item: BasketItem) => void;
}) {
  const { name, spec, quantity, category_code } = item;
  const problem = status && status !== "OK" ? PROBLEMS[status] : null;
  return (
    <li className="flex items-center gap-x-2.5 border-b py-3.5 min-[800px]:py-4">
      <span className={cn("grid size-11 shrink-0 place-items-center rounded-xl max-[365px]:hidden", tileColor(category_code))}>
        <CategoryArt code={category_code} className="size-9" />
      </span>
      <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
        <p className="leading-snug font-bold">{name}</p>
        {spec ? <p className="mt-0.5 text-[13px] text-muted-foreground">{spec}</p> : null}
        {problem ? <p className="mt-1 text-[13px] font-semibold text-[#85450b]">{problem}</p> : null}
      </div>
      {problem ? null : (
        <div role="group" aria-label={`${name} 수량`} className="flex shrink-0 items-center rounded-[10px] border">
          {/* disabled로 바꾸면 누르던 단추가 초점을 잃는다 */}
          <button type="button" aria-label={`${name} 수량 줄이기`} aria-disabled={quantity <= 1} onClick={() => onChange(item, -1)} className={ROUND}>
            <Minus aria-hidden="true" className="size-[18px]" />
          </button>
          <span className="min-w-6 text-center font-bold tabular-nums">{quantity}</span>
          <button type="button" aria-label={`${name} 수량 늘리기`} aria-disabled={quantity >= QUANTITY_MAX} onClick={() => onChange(item, 1)} className={ROUND}>
            <Plus aria-hidden="true" className="size-[18px]" />
          </button>
        </div>
      )}
      <button type="button" id={removeId(item.product_id)} aria-label={`${name} 삭제`} onClick={() => onRemove(item)} className={cn(ROUND, "-mx-1.5 text-muted-foreground")}>
        <Trash2 aria-hidden="true" className="size-[18px]" />
      </button>
    </li>
  );
}
