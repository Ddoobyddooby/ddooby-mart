"use client";

import { useEffect, useRef, useState, useTransition } from "react";
import { LoaderCircle, Plus } from "lucide-react";

import { loadMoreAction, reloadAction, setActiveAction } from "@/app/admin/catalog-actions";
import { ItemForm } from "@/components/admin/catalog/item-form";
import { StatusBadge } from "@/components/admin/catalog/status-badge";
import { Button } from "@/components/ui/button";
import {
  formatBaseQuantity,
  type ActiveFilter,
  type Category,
  type ItemOf,
  type Page,
  type ProductGroup,
  type Region,
  type Resource,
  type Store,
  categoryLabel as categoryDisplayName,
} from "@/lib/admin/catalog";
import { cn } from "@/lib/utils";
import { applyUpdate, focusAfterUpdate, itemVisible, mergeById, resolveReload, type FocusRequest } from "@/lib/admin/list-state";

/** 조사는 이름 뒤가 아니라 고정된 명사 뒤에 붙인다(이름 끝 받침에 따라 바뀌지 않게). */
const LABELS: Record<Resource, { noun: string; object: string; subject: string }> = {
  regions: { noun: "지역", object: "지역을", subject: "지역이" },
  stores: { noun: "마트", object: "마트를", subject: "마트가" },
  categories: { noun: "카테고리", object: "카테고리를", subject: "카테고리가" },
  "product-groups": { noun: "상품군", object: "상품군을", subject: "상품군이" },
};

/** 비활성화 확인 문구(사용자 결정 2026-12-11: 데이터 보존, 재활성화하면 다시 보임). */
const DEACTIVATE_NOTE: Record<Resource, string> = {
  regions: "이 지역과 지역 안의 마트가 소비자 화면에서 빠져요. 데이터는 남고, 다시 활성화하면 보여요.",
  stores: "소비자 화면과 가격 비교에서 빠지고 새 가격을 입력할 수 없어요. 데이터는 남고, 다시 활성화하면 보여요.",
  categories: "소비자 화면의 카테고리 목록에서 빠져요. 데이터는 남고, 다시 활성화하면 보여요.",
  "product-groups": "이 상품군과 상품군 안의 상품이 소비자 화면에서 빠져요. 데이터는 남고, 다시 활성화하면 보여요.",
};

type Props<R extends Resource> = {
  resource: R;
  initialPage: Page<ItemOf<R>>;
  filter: ActiveFilter;
  /** 부모 범위 필터: 마트 지역 또는 상품군 카테고리 */
  scopeId?: string;
  /** 마트: 지역 선택·이름 표시용(비활성 포함 전체) */
  regions?: Region[];
  /** 상품군: 카테고리 선택·이름 표시용(비활성 포함 전체) */
  categories?: Category[];
};

/**
 * 목록 + 등록 + 행별 수정·비활성화/재활성화 + '더 보기'.
 * 변경이 성공하면 (1) API가 돌려준 항목으로 바로 바꾸고 현재 필터에 안 맞으면 빼며 (2) 지금 펼친 개수만큼
 * 목록을 다시 받아 서버 필터·표시 순서를 반영한다(리뷰 codex S2-2). 포커스는 남은 대상으로 옮긴다.
 */
const PARTIAL_RELOAD = "목록이 바뀌는 중이라 최신 순서로 다시 불러오지 못했어요. 새로고침하면 최신 목록을 볼 수 있어요.";

export function CatalogManager<R extends Resource>({ resource, initialPage, filter, scopeId, regions = [], categories = [] }: Props<R>) {
  const [items, setItems] = useState<ItemOf<R>[]>(initialPage.items);
  const [cursor, setCursor] = useState<string | null>(initialPage.nextCursor);
  const [creating, setCreating] = useState(false);
  const [status, setStatus] = useState("");
  const [moreError, setMoreError] = useState<string | null>(null);
  const [loadingMore, startLoadMore] = useTransition();
  const [reloading, startReload] = useTransition();
  const createButtonRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const focusRequest = useRef<FocusRequest | null>(null);
  const [focusTick, setFocusTick] = useState(0);

  // 변경 뒤 포커스: 바로 한 번, 목록을 다시 받은 뒤(행 순서가 바뀌면 포커스가 풀릴 수 있어) 한 번 더
  useEffect(() => {
    const request = focusRequest.current;
    if (!request) return;
    const target =
      request.kind === "row"
        ? listRef.current?.querySelector<HTMLElement>(`[data-row-id="${request.id}"] [data-action="${request.action}"]`)
        : createButtonRef.current;
    if (target && document.activeElement !== target) target.focus();
    if (!reloading) focusRequest.current = null;
  }, [items, focusTick, reloading]);

  /**
   * 펼친 개수만큼 다시 받는다. track: 방금 바꾼 행(필터에 남았는지·바꾸기 전 목록 순서·상태 문구).
   * 다시 받은 범위에 그 행이 없으면(정렬로 뒤쪽에 밀려남) 포커스를 인접 행으로, 문구로 알린다.
   */
  function reload(shown: ItemOf<R>[], track?: { id: string; visible: boolean; prevIds: string[]; message: string }) {
    const count = shown.length;
    startReload(async () => {
      const result = await reloadAction(resource, filter, count, scopeId);
      if (!result.ok) return setMoreError(result.message);
      // 미완료면 받은 결과를 버리고 지금 화면(바꾼 행만 반영된 펼침 상태)과 기존 커서를 둔다(리뷰 codex S2-R4)
      const outcome = resolveReload(
        { items: shown, cursor },
        result,
        focusRequest.current,
        track?.prevIds ?? shown.map((entry) => entry.id),
        track,
      );
      focusRequest.current = outcome.focus;
      if (outcome.notice === "partial") setStatus((current) => `${current} ${PARTIAL_RELOAD}`.trim());
      if (outcome.notice === "moved" && track) setStatus(`${track.message} 수정한 항목이 목록 뒤쪽으로 이동했어요.`);
      setItems(outcome.items);
      setCursor(outcome.cursor);
    });
  }
  const { noun, object, subject } = LABELS[resource];

  // 등록 폼을 닫으면 '등록' 버튼으로 포커스를 돌려준다(버튼은 닫힌 뒤에 다시 그려지므로 effect에서)
  const focusCreateButton = useRef(false);
  useEffect(() => {
    if (!creating && focusCreateButton.current) {
      focusCreateButton.current = false;
      createButtonRef.current?.focus();
    }
  }, [creating]);

  function closeCreate() {
    focusCreateButton.current = true;
    setCreating(false);
  }

  function onCreated(item: ItemOf<R>) {
    closeCreate();
    const visible = itemVisible(resource, item, filter, scopeId);
    const shown = visible ? [item, ...items.filter((entry) => entry.id !== item.id)] : items;
    setItems(shown);
    setStatus(`‘${item.name}’ ${object} 등록했어요.${visible ? "" : " 지금 필터에는 보이지 않아요."}`);
    reload(shown);
  }

  function onUpdated(item: ItemOf<R>, message: string, action: "edit" | "toggle") {
    const result = applyUpdate(items, item, itemVisible(resource, item, filter, scopeId));
    focusRequest.current = focusAfterUpdate(result, item.id, action);
    setItems(result.items);
    setFocusTick((n) => n + 1);
    setStatus(result.removedIndex === null ? message : `${message} 지금 필터에 맞지 않아 목록에서 빠졌어요.`);
    reload(result.items, {
      id: item.id,
      visible: result.removedIndex === null,
      prevIds: items.map((entry) => entry.id),
      message,
    });
  }

  function loadMore() {
    if (!cursor) return;
    setMoreError(null);
    startLoadMore(async () => {
      const result = await loadMoreAction(resource, filter, cursor, scopeId);
      if (!result.ok) return setMoreError(result.message);
      // 재적재와 같은 규칙: 같은 ID는 새로 받은 값·위치로 한 행만(리뷰 codex S2-R4)
      setItems((current) => mergeById(current, result.page.items));
      setCursor(result.page.nextCursor);
    });
  }

  const regionById = new Map(regions.map((region) => [region.id, region]));
  const categoryById = new Map(categories.map((category) => [category.id, category]));

  return (
    <div className="flex flex-col gap-4">
      <p role="status" aria-live="polite" className="min-h-5 text-sm font-medium text-primary [overflow-wrap:anywhere]">
        {status}
      </p>

      {creating ? (
        <section aria-labelledby={`${resource}-create-title`} className="rounded-xl border bg-surface p-4 sm:p-6">
          <h2 id={`${resource}-create-title`} className="mb-4 text-lg font-bold">
            새 {noun} 등록
          </h2>
          <ItemForm
            resource={resource}
            regions={regions}
            categories={categories}
            onSaved={onCreated}
            onCancel={closeCreate}
          />
        </section>
      ) : (
        <div>
          <Button ref={createButtonRef} type="button" onClick={() => setCreating(true)}>
            <Plus aria-hidden />
            {noun} 등록
          </Button>
        </div>
      )}

      {items.length === 0 ? (
        <p className="rounded-xl border border-dashed bg-surface px-4 py-10 text-center text-sm text-muted-foreground">
          {filter === "inactive" ? `비활성 ${subject} 없어요.` : filter === "active" ? `활성 ${subject} 없어요.` : `등록된 ${subject} 없어요.`}
        </p>
      ) : (
        <ul ref={listRef} className="flex flex-col gap-3" aria-label={`${noun} 목록`} aria-busy={reloading}>
          {items.map((item) => (
            <ItemRow
              key={item.id}
              resource={resource}
              item={item}
              regions={regions}
              categories={categories}
              parentLabel={
                resource === "stores"
                  ? regionLabel(regionById, item as Store)
                  : resource === "product-groups"
                    ? categoryLabel(categoryById, item as ProductGroup)
                    : undefined
              }
              onUpdated={onUpdated}
            />
          ))}
        </ul>
      )}

      {cursor ? (
        <div className="flex flex-col items-center gap-2">
          <Button type="button" variant="outline" onClick={loadMore} disabled={loadingMore || reloading} aria-busy={loadingMore}>
            {loadingMore ? (
              <>
                <LoaderCircle aria-hidden className="animate-spin" />
                불러오는 중…
              </>
            ) : (
              "더 보기"
            )}
          </Button>
          {moreError ? (
            <p role="alert" className="text-sm font-medium text-red-700">
              {moreError}
            </p>
          ) : null}
        </div>
      ) : moreError ? (
        <p role="alert" className="text-center text-sm font-medium text-red-700">
          {moreError}
        </p>
      ) : null}
    </div>
  );
}

function regionLabel(regionById: Map<string, Region>, store: Store) {
  const region = regionById.get(store.regionId);
  if (!region) return store.regionCode;
  return region.active ? region.name : `${region.name} (비활성 지역)`;
}

function categoryLabel(categoryById: Map<string, Category>, group: ProductGroup) {
  const category = categoryById.get(group.categoryId);
  const name = category?.name ?? categoryDisplayName({ code: group.categoryCode, name: group.categoryName });
  return category && !category.active ? `${name} (비활성 카테고리)` : name;
}

type RowProps<R extends Resource> = {
  resource: R;
  item: ItemOf<R>;
  regions: Region[];
  categories: Category[];
  parentLabel?: string;
  onUpdated: (item: ItemOf<R>, message: string, action: "edit" | "toggle") => void;
};

function ItemRow<R extends Resource>({ resource, item, regions, categories, parentLabel, onUpdated }: RowProps<R>) {
  const [mode, setMode] = useState<"view" | "edit" | "confirm">("view");
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const editButtonRef = useRef<HTMLButtonElement>(null);
  const toggleButtonRef = useRef<HTMLButtonElement>(null);
  const confirmRef = useRef<HTMLDivElement>(null);
  const returnFocus = useRef<"edit" | "toggle" | null>(null);
  const { object } = LABELS[resource];
  const titleId = `${item.id}-title`;

  // 확인 UI가 열리면 확인 영역으로 포커스, 닫히면 누른 버튼으로 되돌린다
  useEffect(() => {
    if (mode === "confirm") confirmRef.current?.focus();
    if (mode === "view" && returnFocus.current) {
      (returnFocus.current === "edit" ? editButtonRef : toggleButtonRef).current?.focus();
      returnFocus.current = null;
    }
  }, [mode]);

  function close(focus: "edit" | "toggle") {
    returnFocus.current = focus;
    setError(null);
    setMode("view");
  }

  function toggleActive() {
    const next = !item.active;
    setError(null);
    startTransition(async () => {
      const result = await setActiveAction(resource, item.id, next);
      if (!result.ok) {
        setError(result.failure.formError ?? Object.values(result.failure.fieldErrors)[0] ?? "처리하지 못했어요.");
        return;
      }
      // 포커스는 목록(CatalogManager)이 옮긴다: 행이 필터에서 빠질 수 있어서
      setMode("view");
      onUpdated(result.item, `‘${result.item.name}’ ${object} ${next ? "다시 활성화" : "비활성화"}했어요.`, "toggle");
    });
  }

  return (
    <li data-row-id={item.id} aria-labelledby={titleId} className="rounded-xl border bg-surface p-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            {/* 띄어쓰기 없는 긴 이름(최대 100자)도 줄바꿈해 화면 밖으로 넘치지 않게 */}
            <h3 id={titleId} className={cn("min-w-0 font-bold [overflow-wrap:anywhere]", !item.active && "text-muted-foreground")}>
              {item.name}
            </h3>
            <StatusBadge active={item.active} />
          </div>
          <Summary resource={resource} item={item} parentLabel={parentLabel} />
        </div>
        {mode === "view" ? (
          <div className="flex shrink-0 gap-2">
            <Button ref={editButtonRef} data-action="edit" type="button" variant="outline" size="sm" onClick={() => setMode("edit")} aria-describedby={titleId}>
              수정
            </Button>
            <Button ref={toggleButtonRef} data-action="toggle" type="button" variant="outline" size="sm" onClick={() => setMode("confirm")} aria-describedby={titleId}>
              {item.active ? "비활성화" : "재활성화"}
            </Button>
          </div>
        ) : null}
      </div>

      {mode === "edit" ? (
        <section aria-label={`${item.name} 수정`} className="mt-4 border-t pt-4">
          <ItemForm
            resource={resource}
            item={item}
            regions={regions}
            categories={categories}
            onSaved={(saved) => {
              setMode("view");
              onUpdated(saved, `‘${saved.name}’ ${object} 저장했어요.`, "edit");
            }}
            onCancel={() => close("edit")}
          />
        </section>
      ) : null}

      {mode === "confirm" ? (
        <div
          ref={confirmRef}
          tabIndex={-1}
          role="group"
          aria-labelledby={`${item.id}-confirm-title`}
          aria-describedby={`${item.id}-confirm-desc`}
          onKeyDown={(event) => {
            if (event.key === "Escape" && !pending) close("toggle");
          }}
          className="mt-4 rounded-lg border border-amber-300 bg-amber-50 p-4"
        >
          <p id={`${item.id}-confirm-title`} className="font-bold [overflow-wrap:anywhere]">
            ‘{item.name}’ {object} {item.active ? "비활성화할까요?" : "다시 활성화할까요?"}
          </p>
          <p id={`${item.id}-confirm-desc`} className="mt-1 text-sm text-muted-foreground">
            {item.active ? DEACTIVATE_NOTE[resource] : "소비자 화면에 다시 보여요."}
          </p>
          {error ? (
            <p role="alert" className="mt-2 text-sm font-medium text-red-700">
              {error}
            </p>
          ) : null}
          <div className="mt-3 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button type="button" variant="outline" onClick={() => close("toggle")} disabled={pending}>
              취소
            </Button>
            <Button type="button" onClick={toggleActive} disabled={pending} aria-busy={pending}>
              {pending ? (
                <>
                  <LoaderCircle aria-hidden className="animate-spin" />
                  처리 중…
                </>
              ) : item.active ? (
                "비활성화"
              ) : (
                "재활성화"
              )}
            </Button>
          </div>
        </div>
      ) : null}
    </li>
  );
}

function Summary<R extends Resource>({ resource, item, parentLabel }: { resource: R; item: ItemOf<R>; parentLabel?: string }) {
  const rows: [string, string][] = [];
  if (resource === "regions") rows.push(["코드", (item as Region).code]);
  if (resource === "stores") {
    const store = item as Store;
    rows.push(["지역", parentLabel ?? store.regionCode], ["주소", store.address ?? "없음"]);
  }
  if (resource === "product-groups") rows.push(["카테고리", parentLabel ?? categoryDisplayName({ code: (item as ProductGroup).categoryCode, name: (item as ProductGroup).categoryName })]);
  if (resource === "categories") {
    const category = item as Category;
    rows.push(
      ["코드", category.code],
      ["기준량", formatBaseQuantity(category.baseQuantity, category.baseUnit) ?? "확인 불가"],
      ["정렬", String(category.sortOrder)],
    );
  }
  return (
    <dl className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted-foreground">
      {rows.map(([label, value]) => (
        <div key={label} className="flex min-w-0 gap-1">
          <dt>{label}</dt>
          <dd className="min-w-0 font-medium text-foreground [overflow-wrap:anywhere]">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
