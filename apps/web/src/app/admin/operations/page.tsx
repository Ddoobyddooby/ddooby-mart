import type { Metadata } from "next";
import { Suspense } from "react";
import Link from "next/link";

import { AdminShell } from "@/components/admin/admin-shell";
import { AttemptList } from "@/components/admin/operations/attempt-list";
import { orLogin } from "@/components/admin/operations/load";
import { OperationsSection, PartFailed, PartLoading } from "@/components/admin/operations/section-parts";
import { SourceList } from "@/components/admin/operations/source-list";
import { MonthNav, UsagePanel } from "@/components/admin/operations/usage-panel";
import { adminGate } from "@/components/admin/products/admin-page";
import { kstLocalNow } from "@/lib/admin/kst";
import { monthParam } from "@/lib/admin/operations";
import { getSources, getUsage, listAttempts } from "@/lib/admin/operations-server";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "운영" };

const PATH = "/admin/operations";

function hrefOf({ month, failedOnly }: { month?: string | null; failedOnly: boolean }, anchor: string): string {
  const params = new URLSearchParams();
  if (month) params.set("month", month);
  if (failedOnly) params.set("outcome", "failed");
  return `${PATH}${params.size ? `?${params}` : ""}#${anchor}`;
}

/** /admin/operations: AI 비용·공공데이터 상태·추출 기록(T19). ?month=YYYY-MM ?outcome=failed. 영역마다 따로 불러온다. */
export default async function OperationsPage({ searchParams }: PageProps<"/admin/operations">) {
  const params = await searchParams;
  const currentMonth = kstLocalNow().slice(0, 7);
  const month = monthParam(typeof params.month === "string" ? params.month : undefined, currentMonth);
  const failedOnly = params.outcome === "failed";
  const blocked = await adminGate(hrefOf({ month, failedOnly }, "ai-usage").split("#")[0]!);
  if (blocked) return blocked;

  return (
    <AdminShell signedIn section="operations">
      <div className="flex min-w-0 flex-col gap-10">
        <div>
          <h1 className="text-2xl font-bold">운영</h1>
          <p className="mt-1 text-sm text-muted-foreground">AI 비용과 공공데이터 수집 상태, 추출 기록을 확인해요. 시각은 한국 시간이에요.</p>
        </div>
        <OperationsSection id="ai-usage" title="AI 비용">
          <MonthNav month={month ?? currentMonth} currentMonth={currentMonth} hrefOf={(target) => hrefOf({ month: target, failedOnly }, "ai-usage")} />
          <Suspense key={month ?? "current"} fallback={<PartLoading />}>
            <Usage month={month} />
          </Suspense>
        </OperationsSection>
        <OperationsSection id="sources" title="공공데이터 수집">
          <Suspense fallback={<PartLoading />}>
            <Sources />
          </Suspense>
        </OperationsSection>
        <OperationsSection id="attempts" title="추출 기록">
          <nav aria-label="추출 기록 필터" className="self-start">
            <ul className="flex gap-1 rounded-lg border bg-surface p-1">
              {[false, true].map((only) => (
                <li key={String(only)}>
                  <Link
                    href={hrefOf({ month, failedOnly: only }, "attempts")}
                    scroll={false}
                    aria-current={only === failedOnly ? "page" : undefined}
                    className={cn(
                      "flex h-9 items-center rounded-md px-4 text-sm",
                      only === failedOnly ? "bg-primary font-bold text-primary-foreground underline underline-offset-4" : "hover:bg-accent",
                    )}
                  >
                    {only ? "실패만" : "전체"}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
          <Suspense key={String(failedOnly)} fallback={<PartLoading />}>
            <Attempts failedOnly={failedOnly} />
          </Suspense>
        </OperationsSection>
      </div>
    </AdminShell>
  );
}

async function Usage({ month }: { month?: string }) {
  const result = await orLogin(getUsage(month), PATH);
  return result.ok ? <UsagePanel usage={result.value} /> : <PartFailed status={result.status} message="AI 비용을 불러오지 못했어요." />;
}

async function Attempts({ failedOnly }: { failedOnly: boolean }) {
  const result = await orLogin(listAttempts({ failedOnly }), PATH);
  if (!result.ok) return <PartFailed status={result.status} message="추출 기록을 불러오지 못했어요." />;
  // 새로 읽은 첫 쪽이 달라졌으면 펼친 목록을 버리고 다시 시작한다(같으면 펼친 채로 둔다)
  return <AttemptList key={JSON.stringify(result.value.page)} initialPage={result.value.page} readAt={result.value.readAt} failedOnly={failedOnly} />;
}

async function Sources() {
  const result = await orLogin(getSources(), PATH);
  return result.ok ? <SourceList {...result.value} /> : <PartFailed status={result.status} message="공공데이터 상태를 불러오지 못했어요." />;
}
