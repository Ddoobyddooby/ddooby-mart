"use client";

import { ScanBarcode, Search, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from "react";
import { openDetail } from "@/lib/consumer/events";
import { DEFAULT_REGION_CODE, REGION_PARAM, withRegion } from "@/lib/consumer/region";
import { forgetAllSearches, forgetSearch, readSearches, recordSearch, showsSearches } from "@/lib/consumer/recent-searches";
import { NO_CONDITIONS, QUERY_MAX, SEARCH_INPUT_ID, isTooLong, readConditions, searchHref } from "@/lib/consumer/search";
import { openSearch, takeSearchFocus } from "@/lib/consumer/open-search";
import { cn } from "@/lib/utils";

const RECENT_TITLE_ID = `${SEARCH_INPUT_ID}-recent`;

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

  const formRef = useRef<HTMLFormElement>(null);
  const [open, setOpen] = useState(false);
  const [recent, setRecent] = useState<string[]>([]);
  const [removed, setRemoved] = useState("");
  /** 방금 누른 Esc가 입력값을 지울 차례다 */
  const escClears = useRef(false);
  const showRecent = open && recent.length > 0 && showsSearches(draft, conditions.q);

  /** 저장된 목록은 초점을 받은 뒤에 읽는다. 서버가 그린 첫 화면과 어긋나지 않고 다른 탭에서 바뀐 값도 보인다. */
  function openRecent() {
    setRecent(readSearches());
    setRemoved("");
    setOpen(true);
  }

  // 스크립트가 준비되기 전에 받은 초점은 onFocus로 오지 않는다. 그 사이 입력한 글자가 있으면 띄우지 않는다
  const openIfFocused = useEffectEvent(() => {
    const input = inputRef.current;
    if (input && input === document.activeElement && input.value === draft) openRecent();
  });
  useEffect(() => openIfFocused(), []);

  // iOS는 빈 곳을 눌러도 입력 초점이 빠지지 않는다
  useEffect(() => {
    if (!showRecent) return;
    const onPress = (event: PointerEvent) => {
      if (!formRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onPress);
    return () => document.removeEventListener("pointerdown", onPress);
  }, [showRecent]);

  function search(q: string) {
    if (isTooLong(q)) return;
    recordSearch(q);
    setOpen(false);
    const next = { ...conditions, q: q.trim() };
    if (onSearchPage) openSearch(next, regionCode);
    else router.push(searchHref(next, regionCode));
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    search(draft);
  }

  function pick(q: string) {
    inputRef.current?.focus(); // 누른 항목이 사라져도 직접 제출한 것과 같은 자리에서 시작한다
    setDraft(q);
    search(q);
  }

  function forget(q: string, button: HTMLButtonElement) {
    // 키보드로 지웠으면 다음 줄로, 없으면 입력칸으로 옮긴다. 눌러서 지웠으면 초점은 입력칸에 그대로 있다
    if (document.activeElement === button) {
      const next = button.closest("li")?.nextElementSibling?.querySelector<HTMLElement>("[data-forget]");
      (next ?? inputRef.current)?.focus();
    }
    const left = forgetSearch(q);
    setRecent(left);
    setRemoved(left.includes(q) ? "지우지 못했어요." : `‘${q}’ 검색어를 지웠어요.`);
  }

  function forgetAll() {
    inputRef.current?.focus();
    const left = forgetAllSearches();
    setRecent(left);
    setRemoved(left.length > 0 ? "지우지 못했어요." : "최근 검색어를 모두 지웠어요.");
  }

  return (
    // action과 숨은 값은 스크립트가 준비되기 전에 제출했을 때 쓴다
    <form
      ref={formRef}
      action="/search"
      role="search"
      onSubmit={submit}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(event) => {
        const esc = event.key === "Escape" && !event.nativeEvent.isComposing;
        escClears.current = esc && !showRecent;
        if (!esc) return;
        if (showRecent) {
          event.preventDefault(); // 검색칸의 Esc는 입력값까지 지운다. 목록만 닫는다
          inputRef.current?.focus();
        }
        setOpen(false);
      }}
      className={cn("relative", className)}
    >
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
          onFocus={openRecent}
          onClick={() => {
            if (!open) openRecent(); // 초점이 있는 채로 닫았다가 다시 누를 때
          }}
          onChange={(event) => {
            setDraft(event.target.value);
            // 닫으려고 누른 Esc가 입력값을 지웠을 때는 다시 띄우지 않는다
            if (!open && !escClears.current) openRecent();
            escClears.current = false;
          }}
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
      <p role="status" className="sr-only">
        {removed}
      </p>
      {showRecent ? <RecentSearches items={recent} onPick={pick} onForget={forget} onForgetAll={forgetAll} /> : null}
    </form>
  );
}

/** 자판 위로 보이는 높이를 넘지 않게 하고 넘치면 안에서 스크롤한다. 하단 탭(z-20)보다 위에 뜬다. */
function RecentSearches({ items, onPick, onForget, onForgetAll }: {
  items: readonly string[];
  onPick: (q: string) => void;
  onForget: (q: string, button: HTMLButtonElement) => void;
  onForgetAll: () => void;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const panel = panelRef.current;
    const view = window.visualViewport;
    if (!panel || !view) return;
    const fit = () => {
      const room = view.offsetTop + view.height - panel.getBoundingClientRect().top - 8;
      panel.style.maxHeight = `${Math.max(room, 120)}px`; // 가로 화면처럼 자리가 거의 없으면 두 줄은 남긴다
    };
    fit();
    // 목록 안 스크롤은 window까지 올라오지 않는다
    const moves = [[view, "resize"], [view, "scroll"], [window, "scroll"]] as const;
    for (const [target, type] of moves) target.addEventListener(type, fit);
    return () => {
      for (const [target, type] of moves) target.removeEventListener(type, fit);
    };
  }, []);

  return (
    <div
      ref={panelRef}
      role="group"
      aria-labelledby={RECENT_TITLE_ID}
      // 누르는 동안 입력 초점을 지킨다. 초점이 먼저 빠지면 자판과 목록이 닫혀 눌림이 빗나간다
      onMouseDown={(event) => event.preventDefault()}
      className="absolute inset-x-0 top-[calc(3rem+6px)] z-30 scroll-pt-11 overflow-y-auto overscroll-contain rounded-lg border bg-surface shadow-lg"
    >
      <div className="sticky top-0 flex items-center justify-between bg-surface pl-3.5">
        <p id={RECENT_TITLE_ID} className="text-[13px] font-bold text-muted-foreground">
          최근 검색어
        </p>
        <button type="button" onClick={onForgetAll} className="min-h-11 rounded-lg px-3.5 text-[13px] font-semibold text-muted-foreground hover:text-foreground focus-visible:-outline-offset-3">
          모두 지우기
        </button>
      </div>
      <ul>
        {items.map((q) => (
          <li key={q} className="flex items-center">
            <button type="button" onClick={() => onPick(q)} className="min-h-11 min-w-0 flex-1 truncate rounded-lg pl-3.5 text-left text-[15px] font-medium hover:bg-accent focus-visible:-outline-offset-3">
              {q}
            </button>
            <button
              type="button"
              data-forget
              aria-label={`‘${q}’ 지우기`}
              onClick={(event) => onForget(q, event.currentTarget)}
              className="flex size-11 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:-outline-offset-3"
            >
              <X aria-hidden="true" className="size-4.5" />
            </button>
          </li>
        ))}
      </ul>
      <p className="px-3.5 pt-1.5 pb-3 text-xs text-muted-foreground">이 기기에만 저장돼요</p>
    </div>
  );
}
