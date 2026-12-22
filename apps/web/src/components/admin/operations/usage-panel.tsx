import Link from "next/link";
import { ChevronLeft, ChevronRight, TriangleAlert } from "lucide-react";

import { Facts } from "@/components/admin/operations/section-parts";
import { Button } from "@/components/ui/button";
import { budgetView, countText, formatUsd, monthLabel, monthNav, type AiUsage, type ModelUsage } from "@/lib/admin/operations";
import { cn } from "@/lib/utils";

/** 달 이동. 조회에 실패해도 다른 달로 갈 수 있게 자료와 따로 그린다. */
export function MonthNav({ month, currentMonth, hrefOf }: { month: string; currentMonth: string; hrefOf: (month: string | null) => string }) {
  const { previous, next } = monthNav(month, currentMonth);
  return (
    <nav aria-label="달 이동" className="flex items-center gap-2">
      {previous ? (
        <Button asChild variant="outline" size="icon">
          <Link href={hrefOf(previous)} scroll={false} aria-label={`이전 달(${monthLabel(previous)})`}>
            <ChevronLeft aria-hidden />
          </Link>
        </Button>
      ) : null}
      <p aria-live="polite" className="min-w-28 text-center font-bold tabular-nums">
        {monthLabel(month)}
      </p>
      {next ? (
        <Button asChild variant="outline" size="icon">
          <Link href={hrefOf(next === currentMonth ? null : next)} scroll={false} aria-label={`다음 달(${monthLabel(next)})`}>
            <ChevronRight aria-hidden />
          </Link>
        </Button>
      ) : (
        <span className="text-sm text-muted-foreground">이번 달</span>
      )}
    </nav>
  );
}

/** 한도 대비 막대. 예약은 빗금으로도 구분하고, 같은 내용을 옆의 글로 읽을 수 있어 보조 기술에는 숨긴다. */
export function BudgetBar({ usage }: { usage: AiUsage }) {
  const view = budgetView(usage);
  if (view.kind === "unknown") return <p className="text-sm text-muted-foreground">한도 확인 불가: {view.reason}</p>;
  const warn = view.level !== "ok";
  return (
    <div className="flex flex-col gap-2">
      <div aria-hidden className="flex h-3 overflow-hidden rounded-full border bg-muted">
        <span className={cn("h-full", warn ? "bg-red-700" : "bg-primary", usage.used_micro > 0 && "min-w-0.5")} style={{ width: `${view.usedWidth}%` }} />
        <span
          className={cn("h-full bg-[repeating-linear-gradient(135deg,currentColor_0_3px,transparent_3px_6px)]", warn ? "text-red-700" : "text-primary", usage.reserved_micro > 0 && view.usedWidth < 100 && "min-w-0.5")}
          style={{ width: `${view.reservedWidth}%` }}
        />
      </div>
      <p className={cn("flex items-start gap-1.5 text-sm", warn ? "font-semibold text-red-700" : "text-muted-foreground")}>
        {warn ? <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" /> : null}
        {view.note}
      </p>
    </div>
  );
}

export function UsagePanel({ usage }: { usage: AiUsage }) {
  const view = budgetView(usage);
  const { attempts } = usage;
  const amounts: [string, string, string | null][] = [
    ["사용", formatUsd(usage.used_micro), null],
    ["예약", formatUsd(usage.reserved_micro), "아직 정산하지 않은 호출"],
    ["남은 금액", view.kind === "known" ? view.remaining : "확인 불가", null],
    ["한도", view.kind === "known" ? view.budget : "확인 불가", null],
  ];
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-4 rounded-xl border bg-surface p-4">
        <dl className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
          {amounts.map(([term, value, hint]) => (
            <div key={term} className="min-w-0">
              <dt className="text-sm text-muted-foreground">{term}</dt>
              <dd className="text-xl font-bold tabular-nums [overflow-wrap:anywhere]">{value}</dd>
              {hint ? <dd className="text-xs text-muted-foreground">{hint}</dd> : null}
            </div>
          ))}
        </dl>
        <BudgetBar usage={usage} />
        {usage.unknown_micro > 0 ? (
          <p className="text-sm">
            사용 금액 중 <strong className="tabular-nums">{formatUsd(usage.unknown_micro)}</strong>는 실제 사용량을 몰라 예약한 금액을 그대로 넣은 값이에요.
          </p>
        ) : null}
      </div>

      <div className="rounded-xl border bg-surface p-4">
        <h3 className="mb-2 font-bold">추출 시도</h3>
        {attempts.total === 0 ? (
          <p className="text-sm text-muted-foreground">이 달에는 추출한 기록이 없어요.</p>
        ) : (
          <>
            <Facts
              items={[
                ["전체", `${countText(attempts.total)}번`],
                ["성공", `${countText(attempts.succeeded)}번`],
                ["실패", `${countText(attempts.failed)}번`],
                ["끝나지 않음", `${countText(attempts.running)}번`],
                ["AI 호출까지 간 시도", `${countText(attempts.called)}번`],
              ]}
            />
            <p className="mt-2 text-xs text-muted-foreground">비용이 없는 모의(Mock) 추출도 함께 세요.</p>
          </>
        )}
      </div>

      <div className="rounded-xl border bg-surface p-4">
        <h3 className="mb-2 font-bold">모델별 사용</h3>
        {usage.models.length === 0 ? <p className="text-sm text-muted-foreground">이 달에는 비용이 기록된 모델이 없어요.</p> : <ModelTable models={usage.models} />}
      </div>

      <p className="text-xs text-muted-foreground">
        앱이 계산한 금액(USD)이라 OpenAI 청구액과 다를 수 있어요. 평가 도구(T20) 비용은 포함되지 않아요.
      </p>
    </div>
  );
}

const COLUMNS: [label: string, value: (model: ModelUsage) => string][] = [
  ["사용", (m) => formatUsd(m.used_micro)],
  ["예약", (m) => formatUsd(m.reserved_micro)],
  ["정산한 호출", (m) => countText(m.settled_calls)],
  ["정산 전 호출", (m) => countText(m.pending_calls)],
  ["보내지 않은 호출", (m) => countText(m.released_calls)],
  ["입력 토큰", (m) => countText(m.input_tokens)],
  ["출력 토큰", (m) => countText(m.output_tokens)],
];

/** 넓은 화면은 표, 좁은 화면은 모델마다 묶음. 둘 중 하나만 보인다. */
function ModelTable({ models }: { models: ModelUsage[] }) {
  return (
    <>
      <table className="hidden w-full text-right text-sm tabular-nums md:table">
        <caption className="sr-only">모델별 비용과 호출 수</caption>
        <thead className="border-b text-xs text-muted-foreground">
          <tr>
            <th scope="col" className="py-2 pr-2 text-left font-medium">
              모델
            </th>
            {COLUMNS.map(([label]) => (
              <th key={label} scope="col" className="px-2 py-2 font-medium">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {models.map((model) => (
            <tr key={model.model} className="border-b last:border-b-0">
              <th scope="row" className="py-2 pr-2 text-left font-semibold [overflow-wrap:anywhere]">
                {model.model}
              </th>
              {COLUMNS.map(([label, value]) => (
                <td key={label} className="px-2 py-2">
                  {value(model)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <ul aria-label="모델별 비용과 호출 수" className="flex flex-col gap-4 md:hidden">
        {models.map((model) => (
          <li key={model.model}>
            <h4 className="font-semibold [overflow-wrap:anywhere]">{model.model}</h4>
            <dl className="mt-1 text-sm">
              {COLUMNS.map(([label, value]) => (
                <div key={label} className="flex justify-between gap-3 border-b py-1.5 last:border-b-0">
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd className="tabular-nums">{value(model)}</dd>
                </div>
              ))}
            </dl>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-muted-foreground">토큰은 사용량을 확인한 호출만 더한 값이에요.</p>
    </>
  );
}
