import { Suspense } from "react";
import Link from "next/link";
import { ChevronRight } from "lucide-react";

import { AttemptRow } from "@/components/admin/operations/attempt-list";
import { orLogin } from "@/components/admin/operations/load";
import { Facts, PartFailed, PartLoading } from "@/components/admin/operations/section-parts";
import { successFacts } from "@/components/admin/operations/source-list";
import { BudgetBar } from "@/components/admin/operations/usage-panel";
import { SOURCE_LABELS, budgetView, formatUsd } from "@/lib/admin/operations";
import { getSources, getUsage, listAttempts } from "@/lib/admin/operations-server";

/** 관리자 홈 요약(T19). 카드마다 따로 불러와 한 곳이 실패해도 나머지와 메뉴는 보인다. */
export function HomeSummary() {
  return (
    <div className="mt-6 grid items-start gap-3 lg:grid-cols-3">
      <Card id="home-usage" title="이번 달 AI 비용" href="/admin/operations#ai-usage">
        <UsageCard />
      </Card>
      <Card id="home-failures" title="최근 추출 실패" href="/admin/operations?outcome=failed#attempts">
        <FailureCard />
      </Card>
      <Card id="home-sources" title="공공데이터 마지막 성공" href="/admin/operations#sources">
        <SourceCard />
      </Card>
    </div>
  );
}

function Card({ id, title, href, children }: { id: string; title: string; href: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-3 rounded-xl border bg-surface p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 id={id} className="font-bold">
          {title}
        </h2>
        <Link href={href} aria-describedby={id} className="inline-flex shrink-0 items-center py-1 text-sm text-primary underline-offset-4 hover:underline">
          자세히
          <ChevronRight aria-hidden className="size-4" />
        </Link>
      </div>
      <Suspense fallback={<PartLoading bare />}>{children}</Suspense>
    </section>
  );
}

async function UsageCard() {
  const result = await orLogin(getUsage(), "/admin");
  if (!result.ok) return <PartFailed bare status={result.status} message="AI 비용을 불러오지 못했어요." />;
  const usage = result.value;
  const view = budgetView(usage);
  return (
    <>
      <p className="tabular-nums [overflow-wrap:anywhere]">
        <strong className="text-xl">{formatUsd(usage.used_micro + usage.reserved_micro)}</strong>
        <span className="text-sm text-muted-foreground"> / 한도 {view.kind === "known" ? view.budget : "확인 불가"}</span>
      </p>
      <Facts
        items={[
          ["사용", formatUsd(usage.used_micro)],
          ["예약", formatUsd(usage.reserved_micro)],
        ]}
      />
      <BudgetBar usage={usage} />
    </>
  );
}

async function FailureCard() {
  const result = await orLogin(listAttempts({ failedOnly: true, limit: 3 }), "/admin");
  if (!result.ok) return <PartFailed bare status={result.status} message="추출 실패 기록을 불러오지 못했어요." />;
  if (result.value.page.items.length === 0) return <p className="text-sm text-muted-foreground">실패한 추출이 없어요.</p>;
  return (
    <ul className="-mx-4 -mb-4 divide-y border-t">
      {result.value.page.items.map((item) => (
        <AttemptRow key={item.id} item={item} now={result.value.readAt} compact />
      ))}
    </ul>
  );
}

async function SourceCard() {
  const result = await orLogin(getSources(), "/admin");
  if (!result.ok) return <PartFailed bare status={result.status} message="공공데이터 상태를 불러오지 못했어요." />;
  return (
    <ul className="flex flex-col gap-3">
      {result.value.sources.map(({ source, last_success: success }) => (
        <li key={source}>
          <h3 className="text-sm font-semibold">
            {SOURCE_LABELS[source]}
            {success?.origin === "mock" ? " (모의 자료)" : ""}
          </h3>
          {success ? <Facts items={successFacts(success)} /> : <p className="text-sm text-muted-foreground">아직 성공한 수집이 없어요.</p>}
        </li>
      ))}
    </ul>
  );
}
