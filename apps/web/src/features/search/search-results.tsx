"use client";

import { SearchX } from "lucide-react";
import { useCallback, useEffect, useRef } from "react";
import { CategoryArt, tileColor } from "@/components/icons";
import { WonAmount } from "@/components/money/won";
import { SectionError } from "@/components/state/section-states";
import { Button } from "@/components/ui/button";
import { ProductLink } from "@/features/home/product-link";
import { RESULTS_HEADING_ID, openSearch } from "@/lib/consumer/open-search";
import { kstDateOf } from "@/lib/admin/kst";
import { SOURCE_LABELS, productText, unitPriceText } from "@/lib/consumer/offer-text";
import { createPriceFeed, type FeedOptions } from "@/lib/consumer/price-feed";
import {
  NO_CONDITIONS,
  PAGE_SIZE,
  QUERY_MAX,
  SEARCH_INPUT_ID,
  emptyText,
  hasConditions,
  isTooLong,
  loadSearch,
  priceText,
  type SearchConditions,
  type SearchItem,
  type SearchPage,
  type SearchProduct,
} from "@/lib/consumer/search";
import { placeKey, readPlace, savePlace } from "@/lib/consumer/search-place";
import { usePriceFeed } from "@/lib/consumer/use-price-feed";
import { formatDateLabel } from "@/lib/date";
import { cn } from "@/lib/utils";

type Props = SearchConditions & { categoryName?: string; regionCode: string };

function withoutPrice(item: SearchItem): SearchProduct {
  const product: Partial<SearchItem> = { ...item };
  delete product.regular;
  delete product.on_deal;
  return product as SearchProduct;
}
const outlineOf = (page: SearchPage) => page.items.map(withoutPrice);

export function SearchResults(props: Props) {
  const { q, category, group, categoryName, regionCode } = props;
  const conditions = { q, category, group };
  return (
    <section aria-labelledby={RESULTS_HEADING_ID} className="px-5 pt-5 min-[800px]:pt-4">
      <div className="flex min-h-11 items-center justify-between gap-3 border-b-2 border-primary pb-1.5">
        <h2
          id={RESULTS_HEADING_ID}
          tabIndex={-1}
          className="min-w-0 rounded-sm text-[22px] leading-snug font-extrabold [overflow-wrap:anywhere] focus:outline-none"
        >
          {q ? <span className="line-clamp-3">‘{q}’ 검색 결과</span> : category ? (categoryName ?? "카테고리 상품") : "전체 상품"}
        </h2>
        {hasConditions(conditions) ? (
          <Button type="button" variant="ghost" className="-mr-2 h-11 px-2 text-primary" onClick={() => openSearch(NO_CONDITIONS, regionCode)}>
            조건 지우기
          </Button>
        ) : null}
      </div>
      {isTooLong(q) ? (
        <Notice alert title="검색어가 너무 길어요" body={`${QUERY_MAX}자 안으로 줄여서 다시 검색해 주세요.`}>
          <SearchAgainButton />
        </Notice>
      ) : (
        <ResultFeed {...props} />
      )}
    </section>
  );
}

function ResultFeed({ q, category, group, regionCode }: Props) {
  const key = placeKey({ q, category, group }, regionCode);
  const create = useCallback(
    (on: Pick<FeedOptions<SearchPage, SearchProduct[]>, "onState" | "onRegionGone">) => {
      const conditions = { q, category, group };
      return createPriceFeed<SearchPage, SearchProduct[]>({
        ...on,
        outlineOf,
        load: (signal, outline) => loadSearch(conditions, regionCode, { signal, count: Math.max(PAGE_SIZE, outline?.length ?? readPlace(key)?.count ?? 0) }),
        loadMore: (signal, after) => loadSearch(conditions, regionCode, { signal, after }),
      });
    },
    [q, category, group, regionCode, key],
  );
  const { state, start, more } = usePriceFeed(create);

  // 더 보기를 누른 자리에 새 상품이 들어온다. 키보드·스크린리더도 거기서 이어 가게 한다
  const listRef = useRef<HTMLUListElement>(null);
  const continueFrom = useRef<number | null>(null);
  useEffect(() => {
    if (state.kind === "ok" && state.more === "loading") return;
    const index = continueFrom.current;
    continueFrom.current = null;
    if (index === null || state.kind !== "ok" || state.more !== "idle") return;
    listRef.current?.children[index]?.querySelector("a")?.focus({ preventScroll: true });
  }, [state]);

  // 불러온 개수를 방문 기록에 남기고, 뒤로 왔을 때 처음 한 번만 연 상품으로 돌아간다
  const arrivedFor = useRef<unknown>(null);
  useEffect(() => {
    if (state.kind !== "ok") return;
    const count = state.page.items.length;
    const opened = readPlace(key)?.opened ?? null;
    if (arrivedFor.current === create) return savePlace(key, { count, opened });
    arrivedFor.current = create;
    savePlace(key, { count, opened: null });
    // 그사이 다른 곳을 쓰고 있거나 그 상품이 목록에서 빠졌으면 움직이지 않는다
    if (opened === null || document.activeElement !== document.body) return;
    const link = listRef.current?.children[state.page.items.findIndex((item) => item.id === opened)]?.querySelector("a");
    link?.focus({ preventScroll: true });
    link?.scrollIntoView({ block: "center" });
  }, [state, key, create]);

  const page = state.kind === "ok" ? state.page : null;
  const asOf = page && kstDateOf(page.as_of);
  const rows: (SearchProduct | SearchItem)[] = page?.items ?? (state.kind === "loading" ? (state.outline ?? []) : []);
  const empty = page && page.items.length === 0 ? emptyText(page, { q, category, group }) : null;

  return (
    <>
      <p className="sr-only" role="status">
        {state.kind === "loading"
          ? "상품을 불러오는 중이에요."
          : empty
            ? `${empty.title}. ${empty.body}`
            : page
              ? `상품 ${page.items.length}개를 표시했어요.${page.next_cursor ? " 더 볼 상품이 있어요." : ""}`
              : ""}
      </p>
      {state.kind === "error" ? (
        state.rejected ? (
          <Notice alert title="이 조건으로는 찾을 수 없어요" body="검색어를 바꾸거나 조건을 지우고 다시 찾아 주세요.">
            <SearchAgainButton />
          </Notice>
        ) : (
          <SectionError message="상품을 불러오지 못했어요." onRetry={start} />
        )
      ) : empty && page ? (
        <Notice title={empty.title} body={empty.body}>
          {category ? (
            <Button type="button" size="lg" onClick={() => openSearch({ ...NO_CONDITIONS, q }, regionCode)}>
              카테고리 지우기
            </Button>
          ) : null}
          {q || category ? <SearchAgainButton /> : null}
        </Notice>
      ) : (
        <>
          <p className="py-2.5 text-[13px] text-muted-foreground">
            {asOf ? `${formatDateLabel(asOf)} 기준 · ` : ""}최근 7일 안에 확인한 일반가예요. 매장 판매가와 다를 수 있어요.
          </p>
          {rows.length === 0 ? (
            <p className="border-y py-8 text-center text-sm text-muted-foreground">불러오는 중이에요.</p>
          ) : (
            <ul ref={listRef} className="divide-y border-y">
              {rows.map((row) => (
                <li key={row.id}>
                  <ProductRow
                    product={row}
                    price={"regular" in row ? row : null}
                    regionCode={regionCode}
                    onOpen={() => savePlace(key, { count: rows.length, opened: row.id })}
                  />
                </li>
              ))}
            </ul>
          )}
          {page?.incomplete ? <p className="mt-3 text-[13px] text-muted-foreground">정보를 확인할 수 없는 상품은 뺐어요.</p> : null}
          {state.kind === "ok" && state.more === "error" ? (
            <p role="alert" className="mt-4 text-center text-sm">
              더 불러오지 못했어요. 다시 눌러 주세요.
            </p>
          ) : null}
          {state.kind === "ok" && state.page.next_cursor ? (
            <Button
              type="button"
              variant="outline"
              size="lg"
              className="mt-4 w-full"
              aria-disabled={state.more === "loading"}
              onClick={() => {
                if (state.more === "loading") return;
                continueFrom.current = state.page.items.length;
                more();
              }}
            >
              {state.more === "loading" ? "불러오는 중" : "더 보기"}
            </Button>
          ) : null}
        </>
      )}
    </>
  );
}

/** price가 null이면 가격을 다시 확인하는 중이다. 상품은 그대로 두어 보던 자리를 잃지 않게 한다. */
function ProductRow({
  product,
  price,
  regionCode,
  onOpen,
}: {
  product: SearchProduct;
  price: Pick<SearchItem, "regular" | "on_deal"> | null;
  regionCode: string;
  onOpen: () => void;
}) {
  const spec = productText(product);
  const regular = price?.regular;
  const text = regular && regular !== "invalid" ? priceText(product, regular) : null;
  const unitPrice = regular && regular !== "invalid" ? unitPriceText(regular.unit_price) : null;
  return (
    <ProductLink
      product={{ product_id: product.id, name: product.name, spec, category_code: product.category_code }}
      regionCode={regionCode}
      onOpen={onOpen}
      className="block py-3 hover:bg-muted focus-visible:-outline-offset-3 min-[800px]:py-4"
    >
      <span className="flex items-center gap-2.5">
        <span className={cn("grid size-11 shrink-0 place-items-center rounded-[14px]", tileColor(product.category_code))}>
          <CategoryArt code={product.category_code} className="size-9" />
        </span>
        {/* 이름·금액이 길면 금액이 다음 줄로 내려가 가로로 넘치지 않는다 */}
        <span className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-3">
          <span className="min-w-0 flex-[1_1_7rem] [overflow-wrap:anywhere]">
            <strong className="block text-[17px] leading-snug font-bold">{product.name}</strong>
            {spec ? <span className="block text-[13px] text-muted-foreground">{spec}</span> : null}
          </span>
          <span className="ml-auto text-right">
            {regular && regular !== "invalid" ? (
              <span className="block leading-tight">
                {text?.amount ? <span className="mr-1 text-sm font-bold">{text.amount}</span> : null}{" "}
                <WonAmount value={regular.sale_price} className="text-[22px] font-extrabold tracking-tight" unitClassName="text-sm font-bold" />
                <span className="text-sm font-bold">{text?.suffix}</span>
              </span>
            ) : (
              <span className="block text-sm font-medium text-muted-foreground">
                {price === null ? "가격 확인 중" : regular === "invalid" ? "가격 확인 불가" : price.on_deal ? "일반가 없음" : "최근 가격 없음"}
              </span>
            )}
            {unitPrice ? <span className="block text-[13px] text-muted-foreground tabular-nums">{unitPrice}</span> : null}
          </span>
        </span>
      </span>
      {price?.on_deal || (regular && regular !== "invalid") ? (
        <span className="mt-1.5 flex flex-wrap items-center gap-x-[7px] gap-y-1 text-[13px] text-muted-foreground">
          {price?.on_deal ? <span className="rounded-[5px] bg-accent px-1.5 py-0.5 font-bold text-primary">행사 중</span> : null}
          {regular && regular !== "invalid" ? (
            <span>
              일반가 · {text?.stores} · {SOURCE_LABELS[regular.source_type]} {checkedOn(regular.observed_at)}
            </span>
          ) : regular === null ? (
            <span>지금은 행사 가격만 있어요</span>
          ) : null}
        </span>
      ) : null}
    </ProductLink>
  );
}

function checkedOn(observedAt: string): string {
  const day = kstDateOf(observedAt);
  return day ? `${formatDateLabel(day)} 확인` : "확인일 알 수 없음";
}

function Notice({ title, body, alert, children }: { title: string; body: string; alert?: boolean; children?: React.ReactNode }) {
  return (
    <div role={alert ? "alert" : undefined} className="border-b px-2 py-10 text-center text-sm text-muted-foreground">
      <SearchX aria-hidden="true" className="mx-auto mb-2.5 size-9 text-primary" strokeWidth={1.75} />
      <p className="mb-1.5 text-[17px] font-bold text-foreground">{title}</p>
      <p>{body}</p>
      <div className="mt-5 flex flex-wrap justify-center gap-2 empty:hidden">{children}</div>
    </div>
  );
}

function SearchAgainButton() {
  return (
    <Button
      type="button"
      variant="outline"
      size="lg"
      onClick={() => {
        const input = document.getElementById(SEARCH_INPUT_ID) as HTMLInputElement | null;
        input?.focus();
        input?.select();
      }}
    >
      다른 검색어 입력
    </Button>
  );
}
