import { RetryButton } from "@/components/state/retry-button";
import { Button } from "@/components/ui/button";

/** 제목 크기를 불러온 뒤와 맞춰 화면이 튀지 않게 한다. */
export function SectionLoading({ title }: { title: string }) {
  return (
    <section className="px-5 pt-4">
      <h2 className="text-[17px] font-bold min-[800px]:text-[19px]">{title}</h2>
      <p role="status" className="py-8 text-center text-sm text-muted-foreground">
        불러오는 중이에요.
      </p>
    </section>
  );
}

/** 조회 실패. 빈 목록과 다른 문구로, 다시 시도할 수 있게 한다. onRetry가 없으면 화면을 새로 읽는다. */
export function SectionError({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-center gap-3 border-b py-8 text-center text-sm">
      <p>{message}</p>
      {onRetry ? (
        <Button type="button" variant="outline" size="lg" onClick={onRetry}>
          다시 시도
        </Button>
      ) : (
        <RetryButton />
      )}
    </div>
  );
}
