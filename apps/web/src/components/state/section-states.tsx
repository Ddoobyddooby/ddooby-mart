import { RetryButton } from "@/components/state/retry-button";

const TITLE = "text-lg font-bold";

export function SectionLoading({ title }: { title: string }) {
  return (
    <section className="px-5 pt-5">
      <h2 className={TITLE}>{title}</h2>
      <p role="status" className="py-8 text-center text-sm text-muted-foreground">
        불러오는 중이에요.
      </p>
    </section>
  );
}

/** 조회 실패. 빈 목록과 다른 문구로, 다시 시도할 수 있게 한다. */
export function SectionError({ message }: { message: string }) {
  return (
    <div role="alert" className="flex flex-col items-center gap-3 border-b py-8 text-center text-sm">
      <p>{message}</p>
      <RetryButton />
    </div>
  );
}
