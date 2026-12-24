"use client";

import { ScanBarcode, Search } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { openDetail } from "@/lib/consumer/events";
import { DEFAULT_REGION_CODE, REGION_PARAM, withRegion } from "@/lib/consumer/region";
import { NO_CONDITIONS, QUERY_MAX, SEARCH_INPUT_ID, isTooLong, readConditions, searchHref } from "@/lib/consumer/search";
import { openSearch, takeSearchFocus } from "@/lib/consumer/open-search";
import { cn } from "@/lib/utils";

/** 상품 검색창(홈·가격비교). 가격비교에서는 지금 검색어로 채우고, 고른 카테고리·상품군을 유지한 채 검색어만 바꾼다. */
export function SearchBox({ regionCode, className }: { regionCode: string; className?: string }) {
  const router = useRouter();
  const onSearchPage = usePathname() === "/search";
  const params = useSearchParams();
  const conditions = onSearchPage ? readConditions(params) : NO_CONDITIONS;

  // 뒤로 가기·조건 지우기로 주소의 검색어가 바뀌면 입력값도 맞춘다
  const [draft, setDraft] = useState(conditions.q);
  const [shownQuery, setShownQuery] = useState(conditions.q);
  if (shownQuery !== conditions.q) {
    setShownQuery(conditions.q);
    setDraft(conditions.q);
  }
  const tooLong = isTooLong(draft);

  const inputRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (onSearchPage && takeSearchFocus()) inputRef.current?.focus();
  }, [onSearchPage]);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (tooLong) return;
    const next = { ...conditions, q: draft.trim() };
    if (onSearchPage) openSearch(next, regionCode);
    else router.push(searchHref(next, regionCode));
  }

  return (
    // action과 숨은 값은 스크립트가 준비되기 전에 제출했을 때 쓴다
    <form action="/search" role="search" onSubmit={submit} className={className}>
      {regionCode === DEFAULT_REGION_CODE ? null : <input type="hidden" name={REGION_PARAM} value={regionCode} />}
      {conditions.category ? <input type="hidden" name="category" value={conditions.category} /> : null}
      {conditions.group ? <input type="hidden" name="group" value={conditions.group} /> : null}
      <label htmlFor={SEARCH_INPUT_ID} className="sr-only">
        상품 검색
      </label>
      <div
        className={cn(
          "flex h-12 items-center gap-2.5 rounded-lg border bg-surface pr-0.5 pl-3.5 has-[input:focus]:outline-3 has-[input:focus]:outline-offset-2 has-[input:focus]:outline-ring",
          tooLong && "border-red-700",
        )}
      >
        <Search aria-hidden="true" className="size-5 shrink-0 text-foreground" />
        <input
          ref={inputRef}
          id={SEARCH_INPUT_ID}
          name="q"
          type="search"
          enterKeyHint="search"
          autoComplete="off"
          placeholder="상품 이름이나 바코드 번호"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            // 한글 조합을 끝내는 Enter는 검색이 아니다. Safari는 조합이 끝난 뒤에 keyCode 229로 보낸다
            if (event.key === "Enter" && (event.nativeEvent.isComposing || event.keyCode === 229)) event.preventDefault();
          }}
          aria-invalid={tooLong || undefined}
          aria-describedby={`${SEARCH_INPUT_ID}-note`}
          className="h-full w-full min-w-0 bg-transparent text-[15px] font-medium outline-none placeholder:text-muted-foreground focus-visible:outline-none"
        />
        <Link
          href={withRegion("/price-check/scan", regionCode)}
          onNavigate={() => openDetail("/price-check/scan")}
          aria-label="바코드 스캔"
          className="flex size-11 shrink-0 items-center justify-center rounded-lg text-primary hover:bg-accent"
        >
          <ScanBarcode aria-hidden="true" className="size-6" />
        </Link>
      </div>
      <p id={`${SEARCH_INPUT_ID}-note`} aria-live="polite" className={tooLong ? "mt-1.5 text-[13px] font-semibold text-red-700" : "sr-only"}>
        {tooLong ? `검색어는 ${QUERY_MAX}자까지 쓸 수 있어요.` : ""}
      </p>
    </form>
  );
}
