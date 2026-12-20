"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { attachLeaveGuard, resolveInAppLink } from "@/components/admin/collections/leave-guard-core";

export type LeaveAttempt = { kind: "link"; href: string };

/**
 * 저장 안 한 작업이 있는 동안(active) 화면을 떠나기 전에 사용자에게 묻는다.
 * - 새로고침·탭 닫기·다른 주소로 이동·브라우저 뒤로 가기로 사이트를 벗어나는 경우: beforeunload
 * - 앱 안의 링크(목록으로 이동 등): 클릭을 가로채 attempt로 돌려준다. leave()가 router.push로 이동한다(보호 상태는 따로 두지 않는다)
 *
 * 한계(의도한 단순화, T12 재리뷰 1): 앱 안에서 브라우저 뒤로 가기·앞으로 가기는 가로채지 않는다.
 * 기록(history)을 조작해 흡수하는 방식은 반복 편집에서 기록이 쌓이고 보호가 꺼지는 문제가 있어 쓰지 않는다.
 * 대신 저장 안 한 변경이 있을 때 화면에 "저장하지 않은 변경이 있어요" 안내를 계속 보여 준다.
 */
export function useLeaveGuard(active: boolean) {
  const router = useRouter();
  const [attempt, setAttempt] = useState<LeaveAttempt | null>(null);

  useEffect(() => {
    if (!active) return;
    return attachLeaveGuard({
      win: window,
      doc: document,
      resolveLink: (event) => resolveInAppLink(event, window.location),
      onAttempt: (href) => setAttempt({ kind: "link", href }),
    });
  }, [active]);

  const stay = useCallback(() => setAttempt(null), []);
  const leave = useCallback(() => {
    const current = attempt;
    setAttempt(null);
    // 보호를 끄지 않는다: push는 클릭·beforeunload를 거치지 않는다. 이동이 끝나지 않아도 다음 편집·링크는 다시 보호된다
    if (current) router.push(current.href);
  }, [attempt, router]);

  return { attempt, stay, leave };
}
