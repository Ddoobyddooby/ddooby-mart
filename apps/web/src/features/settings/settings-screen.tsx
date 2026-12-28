"use client";

import { Download, Trash2 } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Button } from "@/components/ui/button";
import { pieceCount } from "@/lib/consumer/basket";
import { basket } from "@/lib/consumer/basket-store";
import { useBasket } from "@/lib/consumer/use-basket";
import { clearOffline } from "@/lib/offline/store";
import { installWay, onInstallChange, openInstallPrompt } from "@/lib/pwa/install";

export function SettingsScreen() {
  return (
    <div className="mx-auto w-full max-w-[640px] px-5 pt-6">
      <h1 className="text-[22px] font-extrabold">설정</h1>
      <InstallSection />
      <SavedSection />
      <BasketSection />
    </div>
  );
}

const SECTION = "border-b py-6";
const NOTE = "mt-1 text-sm text-muted-foreground";

/** 이미 설치된 앱에서는 보이지 않는다. 서버는 어느 쪽인지 몰라 비워 둔다. */
function InstallSection() {
  const way = useSyncExternalStore(onInstallChange, installWay, () => null);
  const [guide, setGuide] = useState(false);
  if (way === null || way === "installed") return null;
  return (
    <section aria-labelledby="settings-install" className={SECTION}>
      <h2 id="settings-install" className="text-[17px] font-bold">
        앱으로 쓰기
      </h2>
      <p className={NOTE}>홈 화면에서 바로 열 수 있어요.</p>
      <Button
        type="button"
        size="lg"
        className="mt-4 w-full"
        aria-expanded={way === "prompt" ? undefined : guide}
        onClick={() => (way === "prompt" ? void openInstallPrompt() : setGuide(!guide))}
      >
        <Download aria-hidden="true" className="size-5" />앱 설치
      </Button>
      {guide && way !== "prompt" ? (
        <div className="mt-3 rounded-lg bg-muted px-4 py-3.5 text-[15px]">
          {way === "ios" ? (
            <ol className="list-decimal space-y-1.5 pl-5">
              <li>브라우저의 공유 버튼을 눌러 주세요. 보이지 않으면 메뉴(⋯) 안에 있어요.</li>
              <li>‘홈 화면에 추가’를 선택해 주세요.</li>
            </ol>
          ) : (
            <p>브라우저 메뉴에서 ‘앱 설치’나 ‘홈 화면에 추가’를 선택해 주세요. 메뉴에 없으면 이 브라우저에서는 설치할 수 없어요.</p>
          )}
        </div>
      ) : null}
    </section>
  );
}

function SavedSection() {
  const [state, setState] = useState<"idle" | "busy" | "done" | "failed">("idle");
  const clear = async () => {
    if (state === "busy") return;
    setState("busy");
    setState((await clearOffline()).ok ? "done" : "failed");
  };
  return (
    <section aria-labelledby="settings-saved" className={SECTION}>
      <h2 id="settings-saved" className="text-[17px] font-bold">
        저장한 가격
      </h2>
      <p className={NOTE}>최근에 본 상품 20개와 홈의 할인 가격을 이 기기에만 7일까지 저장해요. 인터넷이 끊겼을 때만 보여 드려요. 장바구니는 함께 지워지지 않아요.</p>
      <Button type="button" variant="outline" size="lg" className="mt-4 w-full" aria-disabled={state === "busy"} onClick={() => void clear()}>
        <Trash2 aria-hidden="true" className="size-5" />
        저장한 가격 지우기
      </Button>
      <p role="status" className="mt-2 min-h-5 text-sm">
        {state === "done" ? "저장한 가격을 지웠어요." : state === "failed" ? "지우지 못했어요. 다시 눌러 주세요." : ""}
      </p>
    </section>
  );
}

/** 저장한 가격과 달리 다시 받을 수 없으므로, 무엇이 지워지는지 보이고 한 번 더 묻는다. */
function BasketSection() {
  const state = useBasket();
  const [asking, setAsking] = useState(false);
  const [result, setResult] = useState<"done" | "failed" | null>(null);
  const items = state.kind === "ready" ? state.items : [];
  const confirming = asking && items.length > 0;
  const openRef = useRef<HTMLButtonElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const moved = useRef(false);
  useEffect(() => {
    if (confirming) cancelRef.current?.focus();
    else if (moved.current) openRef.current?.focus();
    moved.current = confirming;
  }, [confirming]);

  const clear = async () => {
    const outcome = await basket.dispatch({ type: "clear" });
    setAsking(false);
    setResult(outcome === "failed" ? "failed" : "done");
  };
  return (
    <section aria-labelledby="settings-basket" className={SECTION}>
      <h2 id="settings-basket" className="text-[17px] font-bold">
        장바구니
      </h2>
      <p className={NOTE}>
        {state.kind === "ready" && items.length > 0
          ? `담은 상품 ${items.length}종과 수량을 이 기기에만 저장하고 있어요. 가격은 저장하지 않아요.`
          : state.kind === "ready"
            ? "담은 상품이 없어요."
            : state.kind === "failed"
              ? "담은 상품을 읽지 못했어요."
              : "담은 상품을 확인하고 있어요."}
      </p>
      {confirming ? (
        <div role="group" aria-label="장바구니 비우기 확인" className="mt-4 rounded-lg bg-muted px-4 py-3.5">
          <p className="text-[15px] font-semibold">
            담은 상품 {items.length}종(총 {pieceCount(items)}개)이 모두 지워지고 되돌릴 수 없어요.
          </p>
          <div className="mt-3 grid grid-cols-2 gap-2.5">
            <Button ref={cancelRef} type="button" variant="outline" size="lg" onClick={() => setAsking(false)}>
              취소
            </Button>
            <Button type="button" size="lg" onClick={() => void clear()}>
              {items.length}종 지우기
            </Button>
          </div>
        </div>
      ) : (
        <Button
          ref={openRef}
          type="button"
          variant="outline"
          size="lg"
          className="mt-4 w-full aria-disabled:opacity-50"
          aria-disabled={items.length === 0 && state.kind !== "failed"}
          onClick={() => {
            setResult(null);
            if (state.kind === "failed") basket.refresh();
            else if (items.length > 0) setAsking(true);
          }}
        >
          <Trash2 aria-hidden="true" className="size-5" />
          {state.kind === "failed" ? "다시 읽기" : "장바구니 비우기"}
        </Button>
      )}
      <p role="status" className="mt-2 min-h-5 text-sm">
        {result === "done" ? "장바구니를 비웠어요." : result === "failed" ? "비우지 못했어요. 다시 눌러 주세요." : ""}
      </p>
    </section>
  );
}
