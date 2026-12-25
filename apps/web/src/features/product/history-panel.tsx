"use client";

import { ChevronDown } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { WonAmount } from "@/components/money/won";
import { SectionError } from "@/components/state/section-states";
import { Button } from "@/components/ui/button";
import { HistoryChart, StoreMark } from "@/features/product/history-chart";
import { SectionHead } from "@/features/product/price-panels";
import { markOf } from "@/lib/consumer/history-chart";
import { SOURCE_LABELS, checkedText } from "@/lib/consumer/offer-text";
import { createPriceFeed, type FeedOptions } from "@/lib/consumer/price-feed";
import {
  PERIOD_LABELS,
  historyNotice,
  loadPriceHistory,
  narrow,
  recordSpec,
  recordText,
  shownHistory,
  unitValue,
  type HistoryRecord,
  type Period,
  type PriceHistory,
} from "@/lib/consumer/price-history";
import { readProductPlace, saveProductPlace } from "@/lib/consumer/product-place";
import { usePriceFeed } from "@/lib/consumer/use-price-feed";
import { formatDateLabel } from "@/lib/date";
import { cn } from "@/lib/utils";

const PERIODS = ["3m", "1y"] as const;
const FIRST = 20;
const MORE = 50;

/** 가격 이력(시안 A). 탭을 처음 열 때 만들어지므로 그때 처음 조회한다. */
export function HistoryPanel({ productId, regionCode }: { productId: string; regionCode: string }) {
  const [view, setView] = useState(() => readProductPlace(productId).history ?? { period: "3m" as Period, store: null });
  const { period } = view;
  const change = (next: Partial<typeof view>) => {
    const history = { ...view, ...next };
    setView(history);
    saveProductPlace(productId, { history });
  };
  const create = useCallback(
    (on: Pick<FeedOptions<PriceHistory, PriceHistory>, "onState" | "onRegionGone">) =>
      createPriceFeed<PriceHistory, PriceHistory>({ ...on, outlineOf: (p) => p, load: (signal) => loadPriceHistory(productId, regionCode, period, { signal }) }),
    [productId, regionCode, period],
  );
  const { state, start } = usePriceFeed(create);
  const page = shownHistory(state);
  const loading = state.kind === "loading" ? (page ? "가격 이력을 다시 확인하고 있어요." : "가격 이력을 불러오고 있어요.") : "";

  return (
    <div>
      <p className="sr-only" role="status">
        {loading || (page ? `${PERIOD_LABELS[period]} 가격 기록 ${page.records.length}건을 불러왔어요.` : "")}
      </p>
      <div className="lg:max-w-[583px]">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-extrabold">조회 기간</h2>
          <div role="group" aria-label="조회 기간" className="flex rounded-xl bg-muted p-1">
            {PERIODS.map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={value === period}
                onClick={() => value !== period && change({ period: value })}
                className={cn("min-h-11 rounded-lg px-3.5 text-[15px] font-bold", value === period ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent")}
              >
                {PERIOD_LABELS[value]}
              </button>
            ))}
          </div>
        </div>
        <p className="mt-2 text-[13px] text-muted-foreground">
          {page ? <span className="block tabular-nums">{`${formatDateLabel(page.from)} ~ ${formatDateLabel(page.to)}${loading ? " · 다시 확인하는 중" : ""}`}</span> : null}
          확인한 날의 가격이고 현재 판매가와 다를 수 있어요.
        </p>
      </div>
      {page ? (
        // 기간을 바꾸면 고른 점과 펼친 목록을 처음으로 되돌린다
        <HistoryBody key={period} page={page} storeId={view.store} onStore={(store) => change({ store })} onWiden={() => change({ period: "1y" })} />
      ) : state.kind === "error" ? (
        <SectionError message="가격 이력을 불러오지 못했어요." onRetry={start} />
      ) : (
        <p className="py-10 text-center text-sm text-muted-foreground">{loading}</p>
      )}
    </div>
  );
}

type BodyProps = { page: PriceHistory; storeId: string | null; onStore: (id: string | null) => void; onWiden: () => void };

function HistoryBody({ page, storeId, onStore, onWiden }: BodyProps) {
  const { stores, basis } = page;
  const { store, records } = narrow(page, storeId);
  const [picks, setPicks] = useState<string[]>([]);
  const [shown, setShown] = useState(FIRST);
  const listRef = useRef<HTMLUListElement>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const markFor = (id: string) => markOf(stores.findIndex((s) => s.id === id));

  // 다시 읽은 뒤에도 고른 점이 그래프에 있으면 그대로 둔다
  const candidates = picks.map((id) => records.find((r) => r.price_id === id && r.on_chart)).filter((r) => r !== undefined);
  const picked = (picks.length === 1 && candidates[0]) || null;
  // 새 기록이 앞에 끼어들어 고른 행이 밀려도 접히지 않게 한다
  const visible = picked ? Math.max(shown, records.indexOf(picked) + 1) : shown;
  const notice = historyNotice(page);
  const charted = page.records.filter((r) => r.on_chart);
  const dotCount = charted.filter((r) => !store || r.store_id === store.id).length;
  const chartStores = new Set(charted.map((r) => r.store_id)).size;

  const pick = (ids: string[]) => {
    setPicks(ids);
    // 접힌 행의 점이면 그 행까지 펼친다
    if (ids.length === 1) setShown((n) => Math.max(n, records.findIndex((r) => r.price_id === ids[0]) + 1));
  };
  const openRow = () => {
    const row = listRef.current?.querySelector<HTMLElement>("[aria-current]");
    row?.focus({ preventScroll: true });
    row?.scrollIntoView({ block: "center" });
  };
  const pickStore = (id: string | null) => {
    setPicks([]);
    setShown(FIRST);
    onStore(id);
  };

  const storeButtons =
    stores.length > 1 ? (
      <div className="-mx-2 mt-2 flex flex-wrap gap-y-0.5">
        <div role="group" aria-label="마트 하나만 보기" className="contents">
          {stores.map(({ id, name }) => {
            const on = id === store?.id;
            return (
              <button
                key={id}
                type="button"
                aria-pressed={on}
                onClick={() => pickStore(on ? null : id)}
                className={cn(
                  "flex min-h-11 max-w-full items-center gap-1.5 rounded-lg border px-2 text-left text-sm font-bold [overflow-wrap:anywhere] hover:bg-accent",
                  on ? "border-primary bg-accent" : "border-transparent",
                  store && !on && "font-medium text-muted-foreground",
                )}
              >
                <StoreMark mark={markFor(id)} />
                <span className="min-w-0">{name}</span>
              </button>
            );
          })}
        </div>
        {store ? (
          <Button type="button" variant="ghost" className="h-11 px-2 text-primary" onClick={() => pickStore(null)}>
            전체 마트 보기
          </Button>
        ) : null}
      </div>
    ) : stores[0] ? (
      <p className="mt-3 flex items-center gap-1.5 text-sm font-bold [overflow-wrap:anywhere]">
        <StoreMark mark={markFor(stores[0].id)} />
        {stores[0].name}
      </p>
    ) : null;

  return (
    <div className="mt-5 lg:grid lg:grid-cols-[7fr_5fr] lg:gap-x-15">
      <div className="min-w-0">
        {notice ? (
          <>
            <div className="rounded-xl bg-muted px-4 py-8 text-center">
              <h3 className="text-[17px] font-bold">{notice.title}</h3>
              <p className="mt-1 text-sm text-muted-foreground">{notice.body}</p>
              {notice.widen ? (
                <Button type="button" size="lg" className="mt-4" onClick={onWiden}>
                  1년 보기
                </Button>
              ) : null}
            </div>
            {storeButtons}
          </>
        ) : (
          <section aria-labelledby="history-chart">
            <SectionHead id="history-chart" title="마트별 일반가" note={`${basis ? `원 / ${unitValue("1.00", basis)?.per}` : "원"} · ${chartStores}곳`} />
            {storeButtons}
            <p className="mt-2 mb-3 text-[13px] text-muted-foreground">
              {charted.length === 1 ? "일반가를 한 번만 확인했어요. " : "마트마다 그날 가장 낮은 일반가를 점으로 표시해요. "}
              점을 누르면 자세히 볼 수 있어요.
            </p>
            {dotCount > 0 ? (
              <HistoryChart page={page} records={records} markFor={markFor} selected={picked?.price_id ?? null} onPick={pick} onOpenRow={openRow} />
            ) : (
              <p className="py-10 text-center text-sm text-muted-foreground">이 마트는 그래프에 표시할 일반가가 없어요.</p>
            )}
            <div ref={cardRef} role="status" tabIndex={-1} className="rounded-xl outline-none">
              {picked ? (
                <div className="mt-2 rounded-xl bg-accent px-3 pt-3 pb-1">
                  <RecordBody record={picked} page={page} mark={markFor(picked.store_id)} />
                  <div className="mt-1 flex justify-between">
                    <Button type="button" variant="ghost" className="-ml-2 h-11 px-2" onClick={openRow}>
                      목록에서 보기
                      <ChevronDown aria-hidden="true" className="size-4 text-primary" />
                    </Button>
                    <Button type="button" variant="ghost" className="-mr-2 h-11 px-2" onClick={() => pick([])}>
                      선택 해제
                    </Button>
                  </div>
                </div>
              ) : candidates.length > 0 ? (
                <div className="mt-2 rounded-xl bg-muted px-3 py-3">
                  <p className="text-sm font-bold">가까이 있는 점 {candidates.length}개 가운데 골라 주세요.</p>
                  <ul className="mt-1 divide-y">
                    {candidates.map((r) => (
                      <li key={r.price_id}>
                        <button
                          type="button"
                          className="w-full rounded-lg py-2.5 text-left hover:bg-accent"
                          onClick={() => {
                            pick([r.price_id]);
                            // 누른 단추가 사라지므로 초점을 고른 점의 카드로 옮긴다
                            cardRef.current?.focus({ preventScroll: true });
                          }}
                        >
                          <RecordBody record={r} page={page} mark={markFor(r.store_id)} />
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          </section>
        )}
      </div>
      {records.length > 0 ? (
        <section aria-labelledby="history-records" className="mt-9 min-w-0 lg:mt-0">
          <SectionHead id="history-records" title="날짜별 기록" note={`최근순 · ${records.length}건`} />
          {store ? <p className="mt-2.5 text-[13px] font-semibold [overflow-wrap:anywhere]">{store.name}의 기록만 보고 있어요.</p> : null}
          {page.truncated ? (
            <p className="mt-2.5 text-[13px] text-muted-foreground">기록이 많아 최근 {page.received}건만 보여요. 그보다 오래된 기록은 그래프에도 없어요.</p>
          ) : null}
          <ul ref={listRef} className="divide-y border-b">
            {records.slice(0, visible).map((r) => {
              const on = r.price_id === picked?.price_id;
              return (
                <li key={r.price_id} tabIndex={-1} aria-current={on || undefined} className={cn("py-3.5", on && "-mx-3 rounded-xl bg-accent px-3")}>
                  <RecordBody record={r} page={page} mark={markFor(r.store_id)} full />
                </li>
              );
            })}
          </ul>
          <MoreRows shown={visible} total={records.length} listRef={listRef} onMore={() => setShown(visible + MORE)} />
          {page.incomplete ? <p className="mt-2.5 text-[13px] text-muted-foreground">확인할 수 없는 정보는 뺐어요.</p> : null}
        </section>
      ) : null}
    </div>
  );
}

function MoreRows({ shown, total, listRef, onMore }: { shown: number; total: number; listRef: React.RefObject<HTMLUListElement | null>; onMore: () => void }) {
  const from = useRef<number | null>(null);
  // 새로 나온 첫 행에서 이어 읽게 한다
  useEffect(() => {
    if (from.current === null) return;
    (listRef.current?.children[from.current] as HTMLElement | undefined)?.focus({ preventScroll: true });
    from.current = null;
  }, [shown, listRef]);
  if (shown >= total) return null;
  return (
    <Button
      type="button"
      variant="ghost"
      className="mt-1 h-11 w-full text-primary"
      aria-label={`날짜별 기록 더 보기, ${total - shown}건 남음`}
      onClick={() => {
        from.current = shown;
        onMore();
      }}
    >
      더 보기 · {total - shown}건 남음
      <ChevronDown aria-hidden="true" className="size-4" />
    </Button>
  );
}

/** 기록 하나. 목록(full)에서는 기간·조건과 그래프에 없는 이유까지 적는다. 단추 안에서도 쓰므로 span만 쓴다. */
function RecordBody({ record, page, mark, full }: { record: HistoryRecord; page: PriceHistory; mark: ReturnType<typeof markOf>; full?: boolean }) {
  const text = recordText(record, page.as_of);
  const unit = unitValue(record.value, page.basis);
  const spec = recordSpec(record, page);
  const price = "text-xl leading-tight font-extrabold tracking-tight";
  return (
    <span className="block">
      <span className="flex flex-wrap items-start justify-between gap-x-3">
        <span className="min-w-0 flex-[1_1_8rem] [overflow-wrap:anywhere]">
          <span className="flex items-start gap-1.5 text-base leading-snug font-bold">
            <StoreMark mark={mark} className="mt-[3px]" />
            <span className="min-w-0">{record.store_name}</span>
          </span>
          <span className="block text-[13px] text-muted-foreground">
            {checkedText(record.observed_at)} · {SOURCE_LABELS[record.source_type]}
          </span>
        </span>
        <span className="ml-auto text-right">
          {unit ? (
            <>
              <span className="block text-[13px] text-muted-foreground">{unit.per}당</span>
              <span className={cn("block tabular-nums", price)}>{unit.amount}</span>
            </>
          ) : (
            <WonAmount value={record.sale_price} className={cn("block", price)} unitClassName="text-sm font-bold" />
          )}
          <span className={cn("mt-1 inline-block rounded-[5px] px-1.5 py-0.5 text-[13px] font-bold", record.price_type === "REGULAR" ? "bg-accent text-primary" : "bg-[#fff0d8] text-[#904106]")}>
            {text.label}
          </span>
          {spec ? (
            <span className="block text-[13px] text-muted-foreground">
              {spec}
              {unit ? (
                <>
                  {" "}
                  · <WonAmount value={record.sale_price} />
                </>
              ) : null}
            </span>
          ) : null}
        </span>
      </span>
      {text.period && (full || record.price_type === "REGULAR") ? (
        <span className="mt-1 block text-[13px] text-muted-foreground [overflow-wrap:anywhere]">
          {text.ended ? <strong className="mr-1.5 inline-block rounded-[5px] bg-muted px-1.5 py-0.5 text-foreground">{text.ended}</strong> : null}
          {text.period}
          {text.details.length > 0 ? <span className="block">{text.details.join(" · ")}</span> : null}
        </span>
      ) : null}
      {full && text.reason ? <span className="mt-1 block text-[13px] text-muted-foreground">{text.reason}</span> : null}
    </span>
  );
}
