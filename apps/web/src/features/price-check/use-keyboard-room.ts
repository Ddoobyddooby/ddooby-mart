import { useCallback, useEffect, useRef, type RefObject } from "react";

/** 자판 위에 자동 입력 줄이 늦게 붙거나 브라우저가 입력칸을 따로 옮긴 뒤에 한 번 더 맞춘다 */
const SETTLE_MS = 300;

/**
 * 자판이 올라와 좁아진 화면에서 쓰던 칸과 제출 버튼을 함께 보이게 한다. 이미 보이면 움직이지 않는다.
 * 사용자가 직접 스크롤하면 다른 칸으로 옮기거나 제출할 때까지 손대지 않는다.
 * 돌려주는 함수는 오류 문구처럼 화면 안의 높이가 바뀌었을 때 부른다.
 */
export function useKeyboardRoom(buttonRef: RefObject<HTMLButtonElement | null>): () => void {
  const moved = useRef(false);

  const reveal = useCallback(() => {
    const button = buttonRef.current;
    const field = document.activeElement;
    if (moved.current || !button || !(field instanceof HTMLInputElement) || field.form !== button.form) return;
    // scrollIntoView는 문서가 짧아 스크롤할 것이 없어도 자판에 가린 만큼 보이는 영역을 옮긴다
    button.scrollIntoView({ block: "nearest" });
    // 둘 다 들어가지 않으면 쓰던 칸이 먼저다
    field.scrollIntoView({ block: "nearest" });
  }, [buttonRef]);

  useEffect(() => {
    const form = buttonRef.current?.form;
    if (!form) return;
    const stop = new AbortController();
    const { signal } = stop;
    let timer: ReturnType<typeof setTimeout>;
    const keep = () => {
      reveal();
      clearTimeout(timer);
      timer = setTimeout(reveal, SETTLE_MS);
    };
    const again = () => {
      moved.current = false;
      keep();
    };
    const byHand = () => void (moved.current = true);
    form.addEventListener("focusin", again, { signal });
    form.addEventListener("submit", again, { signal });
    window.visualViewport?.addEventListener("resize", keep, { signal });
    window.addEventListener("touchmove", byHand, { signal, passive: true });
    window.addEventListener("wheel", byHand, { signal, passive: true });
    return () => {
      stop.abort();
      clearTimeout(timer);
    };
  }, [buttonRef, reveal]);

  return reveal;
}
