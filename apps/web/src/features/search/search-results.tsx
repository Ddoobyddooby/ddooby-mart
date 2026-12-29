"use client";

import { SearchX } from "lucide-react";
import { useCallback, useEffect, useRef } from "react";
import { SectionError } from "@/components/state/section-states";
import { Button } from "@/components/ui/button";
import { PriceNote, ProductRow } from "@/features/search/product-row";
import { RESULTS_HEADING_ID, openSearch } from "@/lib/consumer/open-search";
import { productText } from "@/lib/consumer/offer-text";
import type { FeedOptions } from "@/lib/consumer/price-feed";
import {
  NO_CONDITIONS,
  QUERY_MAX,
  SEARCH_INPUT_ID,
  emptyText,
  hasConditions,
  isTooLong,
  type SearchConditions,
  type SearchItem,
  type SearchPage,
  type SearchProduct,
} from "@/lib/consumer/search";
import { createSearchFeed } from "@/lib/consumer/search-feed";
import { placeKey, readPlace, savePlace } from "@/lib/consumer/search-place";
import { usePriceFeed } from "@/lib/consumer/use-price-feed";

type Props = SearchConditions & { categoryName?: string; regionCode: string };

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
    (on: Pick<FeedOptions<SearchPage, SearchProduct[]>, "onState" | "onRegionGone">) =>
      createSearchFeed({ q, category, group }, regionCode, on),
    [q, category, group, regionCode],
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
          <PriceNote asOf={page?.as_of} />
          {rows.length === 0 ? (
            <p className="border-y py-8 text-center text-sm text-muted-foreground">불러오는 중이에요.</p>
          ) : (
            <ul ref={listRef} className="divide-y border-y">
              {rows.map((row) => (
                <li key={row.id}>
                  <ProductRow
                    product={{ id: row.id, name: row.name, spec: productText(row), category_code: row.category_code }}
                    price={"regular" in row ? row : "loading"}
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
