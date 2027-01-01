"use client";

import { memo, useCallback, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Check, ChevronDown, ChevronUp, FileText, Globe, LoaderCircle, RefreshCw, TriangleAlert } from "lucide-react";

import { useLeaveGuard } from "@/components/admin/collections/use-leave-guard";
import { ConfirmBox } from "@/components/admin/products/confirm-box";
import { EvidenceViewer } from "@/components/admin/review/evidence-viewer";
import { ItemEditor } from "@/components/admin/review/item-editor";
import { PublishPanel } from "@/components/admin/review/publish-panel";
import { DecisionBadge, ItemStateBadges } from "@/components/admin/review/review-badge";
import { WonAmount } from "@/components/money/won";
import { Button } from "@/components/ui/button";
import type { CallResult } from "@/lib/admin/collections-client";
import type { AdminCollection } from "@/lib/admin/collections-types";
import { newIdempotencyKey } from "@/lib/admin/prices";
import { adminLoginHref } from "@/lib/admin/redirect";
import {
  BLOCKED,
  EMPTY_DRAFT,
  FILTER_LABELS,
  REVIEW_FILTERS,
  approvalBlockers,
  approvalProductId,
  buildPatch,
  buildPublish,
  canApprove,
  canBulkSelect,
  canPublish,
  completeBlocker,
  createPublishKeys,
  errorText,
  inFilter,
  isDirty,
  isOpen,
  keepChecks,
  mapReviewFailure,
  matchOf,
  openDecision,
  productSpec,
  publishFormOf,
  publishTargets,
  refsOf,
  reviewCounts,
  rowKeyAction,
  withCheck,
  type Checks,
  type Draft,
  type Extraction,
  type FieldMessages,
  type ItemMatch,
  type ItemRef,
  type MatchMap,
  type ReviewFilter,
  type ReviewItem,
} from "@/lib/admin/review";
import { createReviewApi, type ItemAction } from "@/lib/admin/review-client";
import { cn } from "@/lib/utils";

const ACTION_DONE: Record<ItemAction, string> = { hold: "보류했어요", reject: "반려했어요", reopen: "검수 대기로 되돌렸어요" };
const rowId = (itemId: string) => `review-item-${itemId}`;
type Notice = { kind: "status" | "alert"; text: string; list?: string[] };

/**
 * 검수 화면 A안(T16): 왼쪽 근거 이미지, 오른쪽 품목 표, 아래 고정 줄.
 * 승인은 검수 확정이고 공개가 아니다(BR-005). 공개·검수 완료는 따로 확인한 뒤 한다(T17). 요청은 한 번에 하나만 보낸다(busy).
 */
export function ReviewScreen({ collection, extraction, initialMatches }: { collection: AdminCollection; extraction: Extraction; initialMatches: MatchMap | null }) {
  const router = useRouter();
  const [api] = useState(() => createReviewApi());
  const [items, setItems] = useState(extraction.items);
  const [matches, setMatches] = useState(initialMatches);
  const [filter, setFilter] = useState<ReviewFilter>("all");
  const [activeId, setActiveId] = useState<string | null>(extraction.items[0]?.id ?? null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [position, setPosition] = useState(extraction.items[0]?.evidence_images[0] ?? 1);
  const [checked, setChecked] = useState<Checks>({});
  const [drafts, setDrafts] = useState<Readonly<Record<string, Draft>>>({});
  const [fieldErrors, setFieldErrors] = useState<{ itemId: string; errors: FieldMessages } | null>(null);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  /** 열려 있는 확인: 수집 반려 · 검수 완료 · 공개(열 때 본 품목) */
  const [asking, setAsking] = useState<"reject" | "complete" | { publish: ItemRef[] } | null>(null);
  const [publishForm, setPublishForm] = useState(() => publishFormOf(extraction.document));
  const [publishErrors, setPublishErrors] = useState<FieldMessages>({});
  const [publishKey] = useState(() => createPublishKeys(newIdempotencyKey));

  const readOnly = extraction.status !== "PENDING_REVIEW";
  const dirtyOf = (item: ReviewItem) => isDirty(item, drafts[item.id]);
  const visible = items.filter((item) => inFilter(filter, item, matchOf(item, matches)));
  const approvable = (item: ReviewItem) => !readOnly && canApprove(item, matchOf(item, matches), dirtyOf(item));
  const selected = items.filter((item) => checked[item.id] && approvable(item));
  const bulk = readOnly ? [] : visible.filter((item) => canBulkSelect(item, matchOf(item, matches), dirtyOf(item)));
  const allChecked = bulk.length > 0 && bulk.every((item) => checked[item.id]);
  // 못 받았거나, 품목과 다른 시점에 계산된 추천(matchOf)
  const staleMatches = !readOnly && items.some((item) => isOpen(item) && !matchOf(item, matches));
  const counts = reviewCounts(items);
  const publishing = asking !== null && typeof asking === "object" ? publishTargets(items, asking.publish) : [];
  const completeBlocked = completeBlocker(items);
  const active = items.find((item) => item.id === activeId);
  // 필터로 가려진 품목 대신 첫 행이 Tab 초점을 받는다
  const tabStopId = visible.some((item) => item.id === activeId) ? activeId : visible[0]?.id;
  const guard = useLeaveGuard(busy || items.some(dirtyOf));

  /** 요청 하나를 끝까지. 진행 중이면 무시한다(빠른 두 번 누르기). */
  const run = async (work: () => Promise<void>) => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setNotice(null);
    try {
      await work();
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  const activate = useCallback((item: ReviewItem) => {
    setActiveId(item.id);
    const first = item.evidence_images[0];
    if (first !== undefined) setPosition(first);
  }, []);
  const toggle = useCallback(
    (item: ReviewItem) => {
      activate(item);
      setExpandedId((current) => (current === item.id ? null : item.id));
    },
    [activate],
  );
  const check = useCallback((item: ReviewItem, match: ItemMatch | undefined, on: boolean) => setChecked((current) => withCheck(current, item, match, on)), []);
  const focusRow = (itemId: string) => requestAnimationFrame(() => document.getElementById(rowId(itemId))?.focus());

  /** 품목·추천은 여기로만 바꾼다: 체크할 때 본 것과 달라진 품목의 체크를 함께 푼다. */
  const commit = (nextItems: ReviewItem[], nextMatches: MatchMap | null) => {
    setItems(nextItems);
    setMatches(nextMatches);
    setChecked((current) => keepChecks(current, nextItems, nextMatches));
  };
  /** 추천은 품목 version마다 다시 계산한다. 받지 못했으면 옛 추천을 버린다. */
  const loadMatches = async () => {
    const result = await api.matches(collection.id);
    return result.ok ? result.data : null;
  };

  /** 바뀐 품목 반영. 필터에서 빠진 행이 초점을 갖고 있었으면 같은 자리의 행으로 옮긴다. */
  const applyChanged = (changed: ReviewItem[], nextMatches: MatchMap | null) => {
    const byId = new Map(changed.map((item) => [item.id, item]));
    const next = items.map((item) => byId.get(item.id) ?? item);
    commit(next, nextMatches);
    const nextVisible = next.filter((item) => inFilter(filter, item, matchOf(item, nextMatches)));
    if (!activeId || nextVisible.some((item) => item.id === activeId)) return;
    const neighbor = nextVisible[Math.min(Math.max(0, visible.findIndex((item) => item.id === activeId)), nextVisible.length - 1)];
    if (!neighbor) return;
    activate(neighbor);
    focusRow(neighbor.id);
  };
  const dropDraft = (itemId: string) =>
    setDrafts((current) => {
      const next = { ...current };
      delete next[itemId];
      return next;
    });

  const reload = async () => {
    const [nextExtraction, nextMatches] = await Promise.all([api.extraction(collection.id), loadMatches()]);
    if (nextExtraction.ok && nextExtraction.data.status !== extraction.status) return router.refresh();
    commit(nextExtraction.ok ? nextExtraction.data.items : items, nextMatches);
    if (!nextExtraction.ok) setNotice({ kind: "alert", text: "최신 상태를 불러오지 못했어요. 화면을 새로 고친 뒤 확인해 주세요." });
  };

  const fail = async (result: Extract<CallResult<unknown>, { ok: false }>, itemId?: string, blocked?: string) => {
    const failure = mapReviewFailure(result, blocked);
    if (failure.reload === "login") return router.push(adminLoginHref(`/admin/collections/${collection.id}`));
    const nameOf = (id: string) => `${items.find((item) => item.id === id)?.item_no ?? "?"}번`;
    setNotice({ kind: "alert", text: failure.message, list: failure.itemErrors.map((error) => `${nameOf(error.itemId)} — ${error.text}`) });
    if (itemId && Object.keys(failure.fieldErrors).length > 0) setFieldErrors({ itemId, errors: failure.fieldErrors });
    if (failure.reload === "page") router.refresh();
    if (failure.reload === "items") await reload();
    return failure;
  };

  const applyDraft = (item: ReviewItem) =>
    run(async () => {
      const patch = buildPatch(item, drafts[item.id] ?? EMPTY_DRAFT);
      setFieldErrors(patch.ok ? null : { itemId: item.id, errors: patch.fieldErrors });
      if (!patch.ok) return;
      const result = await api.updateItem(collection.id, item.id, patch.body);
      if (!result.ok) return void (await fail(result, item.id));
      dropDraft(item.id);
      applyChanged([result.data], await loadMatches());
      setNotice({ kind: "status", text: `${item.item_no}번 수정을 적용했어요.` });
    });

  const act = (item: ReviewItem, action: ItemAction) =>
    run(async () => {
      const result = await api.transition(collection.id, item, action);
      if (!result.ok) return void (await fail(result, item.id));
      if (action === "reject") dropDraft(item.id);
      applyChanged([result.data], await loadMatches());
      setNotice({ kind: "status", text: `${item.item_no}번을 ${ACTION_DONE[action]}.` });
    });

  const approve = () =>
    run(async () => {
      const result = await api.approve(
        collection.id,
        selected.map((item) => checked[item.id]!),
      );
      if (!result.ok) return void (await fail(result));
      applyChanged(result.data, matches);
      setNotice({ kind: "status", text: `${result.data.length}개를 승인했어요. 아직 공개되지 않아요.` });
    });

  const askPublish = (targets: ReviewItem[]) => {
    setPublishErrors({});
    setAsking({ publish: refsOf(targets) });
  };
  const publish = () =>
    run(async () => {
      const built = buildPublish(publishing, publishForm);
      setPublishErrors(built.ok ? {} : built.fieldErrors);
      if (!built.ok) return;
      const result = await api.publish(collection.id, { ...built.body, idempotency_key: publishKey(built.body) });
      if (!result.ok) {
        const failure = await fail(result, undefined, BLOCKED.publish);
        if (failure) setPublishErrors(failure.fieldErrors);
        return;
      }
      setAsking(null);
      applyChanged(result.data, matches);
      setNotice({ kind: "status", text: `${result.data.length}개를 공개했어요.` });
    });

  const complete = () =>
    run(async () => {
      const result = await api.complete(collection.id, refsOf(items.filter(isOpen)));
      setAsking(null);
      if (!result.ok) return void (await fail(result, undefined, BLOCKED.complete));
      setDrafts({});
      router.refresh();
    });

  const rejectCollection = () =>
    run(async () => {
      const result = await api.rejectCollection(collection.id);
      setAsking(null);
      if (!result.ok) return void (await fail(result, undefined, BLOCKED.rejectCollection));
      setDrafts({});
      router.refresh();
    });

  const onKeyDown = (event: React.KeyboardEvent<HTMLElement>) => {
    if (event.defaultPrevented || event.nativeEvent.isComposing || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const target = event.target as HTMLElement;
    const action = rowKeyAction(event.key, { editing: target.matches("input:not([type=checkbox]), select, textarea"), control: target.matches("a, button, input, select, textarea") });
    if (!action) return;
    const index = visible.findIndex((item) => item.id === tabStopId);
    const current = visible[index];
    if (!current) return;
    event.preventDefault();
    if (action === "toggle") return toggle(current);
    const next = visible[index + (action === "next" ? 1 : -1)];
    if (!next) return;
    activate(next);
    // 펼쳐 보던 중이면 다음 품목도 펼친 채로 이어 본다
    if (expandedId === current.id) setExpandedId(next.id);
    focusRow(next.id);
  };

  const document_ = extraction.document;
  const hiddenSelected = selected.filter((item) => !visible.includes(item)).length;

  return (
    <div className="flex flex-1 flex-col gap-4">
      {document_ ? (
        <section aria-label="AI가 읽은 문서 정보" className="flex flex-wrap items-center gap-x-8 gap-y-2 rounded-xl border bg-surface px-5 py-3 text-sm">
          <h2 className="inline-flex items-center gap-2 font-bold text-primary">
            <FileText aria-hidden className="size-4" />
            AI가 읽은 문서 정보
          </h2>
          <dl className="flex flex-wrap gap-x-8 gap-y-1">
            {[
              ["마트 이름", document_.store_name],
              ["관측 일시", document_.observed_at],
              ["행사 기간", document_.promotion_start || document_.promotion_end ? `${document_.promotion_start ?? "?"} ~ ${document_.promotion_end ?? "?"}` : null],
            ].map(([term, value]) => (
              <div key={term} className="flex gap-2">
                <dt className="text-muted-foreground">{term}</dt>
                <dd className="[overflow-wrap:anywhere]">{value ?? "—"}</dd>
              </div>
            ))}
          </dl>
          {document_.review_errors.map((error) => (
            <p key={`${error.field}-${error.type}`} className="inline-flex items-center gap-1 font-medium text-red-700">
              <TriangleAlert aria-hidden className="size-4" />
              {errorText(error)}
            </p>
          ))}
        </section>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div role="group" aria-label="품목 필터" className="flex flex-wrap gap-2">
          {REVIEW_FILTERS.map((name) => (
            <Button key={name} type="button" size="sm" className="h-9" variant={filter === name ? "default" : "outline"} aria-pressed={filter === name} onClick={() => setFilter(name)}>
              {FILTER_LABELS[name]} {items.filter((item) => inFilter(name, item, matchOf(item, matches))).length}
            </Button>
          ))}
        </div>
        <p className="text-sm text-muted-foreground">↑ ↓ 품목 이동 · Enter 펼치기</p>
      </div>

      {staleMatches ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          최신 매칭 추천을 불러오지 못한 품목이 있어요. 상품을 검색해 고를 수는 있어요.
          <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => void run(reload)}>
            <RefreshCw aria-hidden />
            추천 다시 불러오기
          </Button>
        </div>
      ) : null}
      {guard.attempt ? (
        <div role="alertdialog" aria-label="화면 이동 확인" className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          <p>{busy ? "지금 저장하는 중이에요. 나가면 결과를 확인하지 못할 수 있어요." : "적용하지 않은 수정이 있어요. 나가면 사라져요."}</p>
          <Button type="button" variant="outline" size="sm" autoFocus onClick={guard.stay}>
            머무르기
          </Button>
          <Button type="button" size="sm" className="bg-red-700 text-white hover:bg-red-800" onClick={guard.leave}>
            나가기
          </Button>
        </div>
      ) : null}

      <div className="grid flex-1 items-start gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,9fr)]">
        <EvidenceViewer collection={collection} position={position} evidence={active?.evidence_images ?? []} onPosition={setPosition} />
        <section aria-label="품목" onKeyDown={onKeyDown} className="@container relative overflow-x-auto rounded-xl border bg-surface">
          <table className="w-full text-left text-sm">
            <thead className="border-b text-xs text-muted-foreground">
              <tr>
                <th scope="col" className="w-10 px-3 py-2">
                  <input
                    type="checkbox"
                    aria-label="보이는 품목 모두 선택(보류·AI 불확실 품목 제외)"
                    title="보류·AI 불확실 품목은 하나씩 확인하고 선택해 주세요"
                    className="size-4 accent-primary"
                    disabled={busy || bulk.length === 0}
                    checked={allChecked}
                    onChange={() => bulk.forEach((item) => check(item, matchOf(item, matches), !allChecked))}
                  />
                </th>
                {["번호", "상품명 원문", "판매가", "매칭 판정", "검수"].map((label) => (
                  <th key={label} scope="col" className="px-2 py-2 font-medium whitespace-nowrap">
                    {label}
                  </th>
                ))}
                <th scope="col" className="w-10">
                  <span className="sr-only">펼치기</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {visible.map((item) => {
                const match = matchOf(item, matches);
                const expanded = expandedId === item.id;
                return (
                  <ItemRows
                    key={item.id}
                    item={item}
                    match={match}
                    dirty={dirtyOf(item)}
                    selectable={approvable(item) && !busy}
                    checked={item.id in checked && approvable(item)}
                    active={activeId === item.id}
                    tabStop={tabStopId === item.id}
                    expanded={expanded}
                    onToggle={toggle}
                    onCheck={check}
                  >
                    {expanded ? (
                      <ItemEditor
                        item={item}
                        match={match}
                        draft={drafts[item.id] ?? EMPTY_DRAFT}
                        fieldErrors={fieldErrors?.itemId === item.id ? fieldErrors.errors : {}}
                        readOnly={readOnly}
                        busy={busy}
                        onDraft={(draft) => setDrafts((current) => ({ ...current, [item.id]: draft }))}
                        onApply={() => void applyDraft(item)}
                        onDiscard={() => {
                          dropDraft(item.id);
                          setFieldErrors(null);
                        }}
                        onAction={(action) => void act(item, action)}
                        onPublish={() => askPublish([item])}
                      />
                    ) : null}
                  </ItemRows>
                );
              })}
            </tbody>
          </table>
          {visible.length === 0 ? <p className="p-8 text-center text-sm text-muted-foreground">이 필터에 맞는 품목이 없어요.</p> : null}
        </section>
      </div>

      {publishing.length > 0 ? (
        <PublishPanel originalDate={document_?.observed_at} items={publishing} form={publishForm} fieldErrors={publishErrors} busy={busy} onForm={setPublishForm} onPublish={() => void publish()} onCancel={() => setAsking(null)} />
      ) : null}
      {asking === "complete" ? (
        <ConfirmBox
          title={counts.open > 0 ? `남은 품목 ${counts.open}개를 반려하고 검수를 완료할까요?` : "검수를 완료할까요?"}
          description="완료하면 품목을 더 바꾸거나 공개할 수 없고, 원본 사진은 30일 뒤에 지워져요."
          note={items.some(dirtyOf) ? "적용하지 않은 수정은 사라져요." : undefined}
          confirmLabel={counts.open > 0 ? "반려하고 완료" : "검수 완료"}
          pending={busy}
          onConfirm={() => void complete()}
          onCancel={() => setAsking(null)}
        />
      ) : null}
      {asking === "reject" ? (
        <ConfirmBox
          title="이 수집을 통째로 반려할까요?"
          description="모든 품목의 검수가 끝나고 되돌릴 수 없어요. 승인한 품목도 공개 대상에서 빠져요. 같은 사진은 새 수집으로 다시 올릴 수 있고, 이 수집의 원본 사진은 30일 뒤에 지워져요."
          confirmLabel="수집 반려"
          pending={busy}
          onConfirm={() => void rejectCollection()}
          onCancel={() => setAsking(null)}
        />
      ) : null}

      <div className="sticky bottom-0 z-10 -mx-4 mt-auto flex flex-col gap-2 border-t bg-surface px-4 py-3 sm:-mx-6 sm:px-6">
        {notice ? (
          <div role={notice.kind} className={cn("text-sm font-medium", notice.kind === "alert" ? "text-red-700" : "text-primary")}>
            {notice.text}
            {notice.list?.length ? (
              <ul className="mt-1 max-h-32 list-inside list-disc overflow-y-auto font-normal">
                {notice.list.map((line, index) => (
                  <li key={index}>{line}</li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="flex flex-wrap items-baseline gap-x-4 text-sm">
            <strong className="text-lg">남은 항목 {counts.open}</strong>
            <span>보류 {counts.held}</span>
            <span>반려 {counts.rejected}</span>
            <span>승인(공개 전) {counts.approved}</span>
            <span>공개 {counts.published}</span>
          </p>
          {readOnly ? (
            <p className="text-sm text-muted-foreground">{extraction.status === "COMPLETED" ? "검수를 완료한" : "반려한"} 수집이라 볼 수만 있어요.</p>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <Button type="button" variant="ghost" size="sm" className="text-red-700" disabled={busy || asking === "reject" || counts.published > 0} title={counts.published > 0 ? BLOCKED.rejectCollection : undefined} onClick={() => setAsking("reject")}>
                수집 반려
              </Button>
              <Button type="button" variant="outline" size="sm" className="h-9" disabled={busy || asking === "complete" || completeBlocked !== null} title={completeBlocked ?? undefined} onClick={() => setAsking("complete")}>
                {counts.open > 0 ? "남은 품목 반려하고 완료" : "검수 완료"}
              </Button>
              <span aria-live="polite" className="text-sm font-semibold text-primary">
                {selected.length}개 선택{hiddenSelected > 0 ? `(다른 필터에 ${hiddenSelected}개)` : ""}
              </span>
              <Button type="button" size="lg" disabled={busy || selected.length === 0} aria-busy={busy} onClick={() => void approve()}>
                {busy ? <LoaderCircle aria-hidden className="animate-spin" /> : <Check aria-hidden />}
                승인
              </Button>
              <Button type="button" size="lg" variant="outline" disabled={busy || counts.approved === 0} onClick={() => askPublish(items.filter(canPublish))}>
                <Globe aria-hidden />
                승인 품목 {counts.approved}개 공개
              </Button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

type RowProps = {
  item: ReviewItem;
  match: ItemMatch | undefined;
  dirty: boolean;
  selectable: boolean;
  checked: boolean;
  active: boolean;
  tabStop: boolean;
  expanded: boolean;
  onToggle: (item: ReviewItem) => void;
  onCheck: (item: ReviewItem, match: ItemMatch | undefined, on: boolean) => void;
  children: React.ReactNode;
};

/** 품목 한 줄 + 펼친 줄. 최대 500줄이라 입력할 때마다 모든 줄을 다시 그리지 않게 memo한다(닫힌 줄의 children은 null). */
const ItemRows = memo(function ItemRows({ item, match, dirty, selectable, checked, active, tabStop, expanded, onToggle, onCheck, children }: RowProps) {
  const decision = openDecision(item, match);
  const productId = approvalProductId(item, match);
  const product = item.matched_product ?? match?.candidates.find((candidate) => candidate.product_id === productId);
  const blocked = isOpen(item) && !selectable ? (dirty ? "수정을 먼저 적용해 주세요" : approvalBlockers(item, match).map(errorText).join(", ")) : "";
  const editorId = `${rowId(item.id)}-editor`;
  return (
    <>
      <tr
        id={rowId(item.id)}
        tabIndex={tabStop ? 0 : -1}
        aria-current={active ? "true" : undefined}
        onClick={(event) => {
          if (!(event.target as HTMLElement).closest("a, button, input")) onToggle(item);
        }}
        className={cn("cursor-pointer border-b focus-visible:-outline-offset-2", active ? "bg-accent shadow-[inset_4px_0_0_var(--color-primary)]" : "hover:bg-muted")}
      >
        <td className="px-3 py-2">
          <input
            type="checkbox"
            aria-label={`${item.item_no}번 승인 선택${blocked ? ` (${blocked})` : ""}`}
            title={blocked || undefined}
            className="size-4 accent-primary"
            disabled={!selectable}
            checked={checked}
            onChange={(event) => onCheck(item, match, event.target.checked)}
          />
        </td>
        <td className="px-2 py-2 text-muted-foreground tabular-nums">{item.item_no}</td>
        <td className="px-2 py-2">
          <span className="[overflow-wrap:anywhere]">{item.product_name ?? "—"}</span>
          {product ? (
            <span className="block text-xs text-muted-foreground [overflow-wrap:anywhere]">
              {item.matched_product ? "확정" : "미리 선택"}: {product.name} {productSpec(product)}
            </span>
          ) : null}
        </td>
        {/* WonAmount의 <wbr>은 nowrap이어도 줄을 나눈다. 이 표는 옆으로 밀 수 있으니 금액을 한 줄로 둔다 */}
        <td className="px-2 py-2 whitespace-nowrap [&_wbr]:hidden">{item.sale_price === null ? "—" : <WonAmount value={item.sale_price} />}</td>
        <td className="px-2 py-2">{decision ? <DecisionBadge decision={decision} /> : item.matched_product ? "상품 확정" : "—"}</td>
        <td className="px-2 py-2">
          <ItemStateBadges item={item} dirty={dirty} />
        </td>
        <td className="px-2 py-2">
          <button type="button" aria-expanded={expanded} aria-controls={expanded ? editorId : undefined} aria-label={`${item.item_no}번 ${expanded ? "접기" : "펼치기"}`} className="rounded-md p-1" onClick={() => onToggle(item)}>
            {expanded ? <ChevronUp aria-hidden className="size-4" /> : <ChevronDown aria-hidden className="size-4" />}
          </button>
        </td>
      </tr>
      {expanded ? (
        <tr id={editorId} className="border-b">
          <td colSpan={7} className="p-0">
            {/* 좁은 화면에서 표가 옆으로 밀려도 수정 칸은 보이는 너비에 맞춰 제자리에 둔다 */}
            <div className="sticky left-0 w-[100cqw]">{children}</div>
          </td>
        </tr>
      ) : null}
    </>
  );
});
