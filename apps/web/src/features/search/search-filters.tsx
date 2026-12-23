"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";
import { openSearch } from "@/lib/consumer/open-search";
import type { Category } from "@/lib/consumer/public-api";
import { fetchGroups, hasConditions, type ProductGroup, type SearchConditions } from "@/lib/consumer/search";

type Props = { conditions: SearchConditions; regionCode: string };

export function SearchFilters({ categories, conditions, regionCode }: Props & { categories: readonly Category[] }) {
  const { category } = conditions;
  if (categories.length === 0 && !category) return null;
  return (
    <div className="mt-2 grid gap-2">
      <NativeSelect
        aria-label="카테고리 선택"
        value={category}
        onChange={(event) => {
          // 상품군은 카테고리에 딸린 값이라 함께 버린다
          const next = { ...conditions, category: event.target.value, group: "" };
          // 조건이 모두 없어지면 이 선택 상자도 사라지므로 포커스를 결과로 옮긴다
          openSearch(next, regionCode, { focusResults: !hasConditions(next) });
        }}
      >
        <option value="">전체 카테고리</option>
        {category && !categories.some((c) => c.code === category) ? <option value={category}>확인할 수 없는 카테고리</option> : null}
        {categories.map((c) => (
          <option key={c.code} value={c.code}>
            {c.name}
          </option>
        ))}
      </NativeSelect>
      {category ? <GroupSelect key={category} conditions={conditions} regionCode={regionCode} /> : null}
    </div>
  );
}

/** 카테고리마다 새로 만든다(key). 앞 카테고리의 늦은 응답은 버려진다. */
function GroupSelect({ conditions, regionCode }: Props) {
  const { category, group } = conditions;
  const [groups, setGroups] = useState<ProductGroup[] | "loading" | "error">("loading");
  const [tries, setTries] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void fetchGroups(category, { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) setGroups(result ?? "error");
    });
    return () => controller.abort();
  }, [category, tries]);

  if (groups === "error") {
    return (
      <div role="alert" className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <p>상품군을 불러오지 못했어요.</p>
        <Button
          type="button"
          variant="outline"
          size="lg"
          onClick={() => {
            setGroups("loading");
            setTries(tries + 1);
          }}
        >
          다시 시도
        </Button>
      </div>
    );
  }
  const list = groups === "loading" ? [] : groups;
  return (
    <NativeSelect
      aria-label="상품군 선택"
      value={group}
      disabled={list.length === 0 && !group}
      onChange={(event) => openSearch({ ...conditions, group: event.target.value }, regionCode, { focusResults: false })}
    >
      <option value="">{groups === "loading" ? "상품군 불러오는 중" : list.length === 0 ? "상품군 없음" : "전체 상품군"}</option>
      {group && !list.some((g) => g.id === group) ? (
        <option value={group}>{groups === "loading" ? "상품군 확인 중" : "확인할 수 없는 상품군"}</option>
      ) : null}
      {list.map((g) => (
        <option key={g.id} value={g.id}>
          {g.name}
        </option>
      ))}
    </NativeSelect>
  );
}
