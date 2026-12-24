import { PageShell } from "@/components/layout/page-shell";
import type { RegionState } from "@/lib/consumer/region";

/** 아직 구현하지 않은 탭의 자리 표시 (T02). */
export function ComingSoon({ region, title, description, children }: { region: RegionState; title: string; description?: string; children?: React.ReactNode }) {
  return (
    <PageShell region={region}>
      <section aria-labelledby="page-title" className="mx-auto w-full max-w-[640px] px-5 py-8">
        <h1 id="page-title" className="text-xl font-bold">
          {title}
        </h1>
        <p className="mt-6 rounded-lg border border-dashed bg-surface px-4 py-10 text-center text-sm text-muted-foreground">
          준비 중이에요.
          {description ? <span className="mt-1 block">{description}</span> : null}
        </p>
        {children}
      </section>
    </PageShell>
  );
}
