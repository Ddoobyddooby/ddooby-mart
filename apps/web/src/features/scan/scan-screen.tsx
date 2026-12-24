"use client";

import { CameraOff, CircleCheck, SearchX, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { Button } from "@/components/ui/button";
import { NameSearchLink } from "@/features/search/name-search-link";
import { checkHref } from "@/lib/consumer/price-check-place";
import { keepOpened } from "@/lib/consumer/events";
import { openScannedProduct } from "@/lib/consumer/product-place";
import { withRegion } from "@/lib/consumer/region";
import { codeFromInput } from "@/lib/scan/barcode";
import { createGrabber, openCamera, type CameraProblem } from "@/lib/scan/camera";
import { loadDecoder } from "@/lib/scan/decoder";
import { lookupBarcode, lookupText } from "@/lib/scan/lookup";
import { createScanner, type Scanner, type ScanState } from "@/lib/scan/scanner";
import { cn } from "@/lib/utils";

const CAMERA_TEXT: Record<CameraProblem, { title: string; body: string }> = {
  denied: {
    title: "카메라 권한이 꺼져 있어요",
    body: "주소창 옆 아이콘을 눌러 카메라를 허용한 뒤 다시 시도해 주세요. 그래도 안 되면 휴대폰 설정에서 브라우저의 카메라 권한을 켜 주세요.",
  },
  none: { title: "카메라를 찾지 못했어요", body: "카메라가 있는 기기에서 열거나 아래에 번호를 입력해 주세요." },
  busy: { title: "카메라를 쓸 수 없어요", body: "다른 앱이 카메라를 쓰고 있을 수 있어요. 그 앱을 닫고 다시 시도해 주세요." },
  unsupported: {
    title: "이 브라우저에서는 스캔할 수 없어요",
    body: "https로 시작하는 주소인지 확인하고, 최신 Chrome이나 Safari로 열어 주세요.",
  },
  decoder: { title: "스캔 기능을 불러오지 못했어요", body: "인터넷 연결을 확인하고 다시 시도해 주세요." },
  unknown: { title: "카메라를 켜지 못했어요", body: "잠시 후 다시 시도해 주세요." },
};

const RESULT_ID = "scan-result";

/** forCheck: 가격 체크 탭에서 열었다. 찾은 상품의 상세가 아니라 가격 입력으로 간다. */
export function ScanScreen({ regionCode, forCheck }: { regionCode: string; forCheck: boolean }) {
  const router = useRouter();
  const videoRef = useRef<HTMLVideoElement>(null);
  const frameRef = useRef<HTMLCanvasElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const resultRef = useRef<HTMLHeadingElement>(null);
  const scannerRef = useRef<Scanner | null>(null);
  const [state, setState] = useState<ScanState>({ kind: "starting" });
  /** 읽은 순간의 화면을 멈춰 보이고 있다. 프레임을 얻지 못했으면 체크 표시로 대신한다 */
  const [frozen, setFrozen] = useState(false);

  useEffect(() => keepOpened(), []);

  useEffect(() => {
    const video = videoRef.current;
    const canvas = frameRef.current;
    if (!video || !canvas) return;
    const { grab, clear, hasFrame } = createGrabber(video, canvas);
    const thaw = () => {
      clear();
      setFrozen(false);
    };
    const scanner = createScanner({
      openCamera: (signal, onLost) => openCamera(video, signal, onLost),
      grab,
      loadDecoder,
      lookup: lookupBarcode,
      onState: (next) => {
        if (next.kind === "read") {
          // 이 함수가 끝나면 카메라가 꺼진다. 그 전에 그려 두어야 사이에 검은 화면이 없다
          flushSync(() => {
            setFrozen(hasFrame());
            setState(next);
          });
          navigator.vibrate?.(60); // iOS에는 없다
          return;
        }
        if (!("scanned" in next && next.scanned)) thaw();
        setState(next);
      },
      onFound: (productId) => {
        // 뒤로 가면 카메라가 아니라 스캔 전 화면이 나온다
        if (forCheck) return router.replace(checkHref(productId, regionCode));
        openScannedProduct(productId);
        router.replace(withRegion(`/products/${productId}`, regionCode));
      },
    });
    scannerRef.current = scanner;
    const onVisibility = () => {
      if (!document.hidden) return scanner.show();
      scanner.hide();
      thaw(); // 조회 중이라 화면이 그대로여도 찍은 영상은 남기지 않는다
    };
    document.addEventListener("visibilitychange", onVisibility);
    if (!document.hidden) scanner.start();
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      scanner.dispose();
      clear();
    };
  }, [router, regionCode, forCheck]);

  useEffect(() => {
    if (state.kind === "result") resultRef.current?.focus();
  }, [state]);

  const looking = state.kind === "read" || state.kind === "looking" || state.kind === "found";
  const scanned = state.kind === "read" || (looking && state.scanned) ? state.code : null;
  const still = scanned !== null && frozen;
  const result = state.kind === "result" ? { ...state, ...lookupText(state.problem) } : null;
  const cameraOff = state.kind === "camera-off" ? { ...state, ...CAMERA_TEXT[state.problem] } : null;

  /** 누른 버튼이 사라져도 위치를 잃지 않게 한다. */
  function act(action: (scanner: Scanner) => void) {
    const scanner = scannerRef.current;
    if (!scanner) return;
    stageRef.current?.focus();
    action(scanner);
  }

  return (
    <div className="mx-auto w-full max-w-[560px] px-5 pt-4">
      <h1 className="text-[22px] font-extrabold">바코드 스캔</h1>
      <p role="status" className="sr-only">
        {cameraOff ? `${cameraOff.title}. ${cameraOff.body}` : result ? "" : state.kind === "read" ? `${READ}. ${state.code}` : STATUS[state.kind as keyof typeof STATUS]}
      </p>

      <div ref={stageRef} tabIndex={-1} role="group" aria-label="카메라" className="mt-3 rounded-lg focus:outline-none">
        {/* 비디오는 늘 두어야 다시 스캔할 때 같은 요소에 카메라를 잇는다 */}
        <div className={cn("relative aspect-[4/3] overflow-hidden rounded-lg bg-[#142f27]", (result || cameraOff) && "hidden")}>
          {/* 켜는 동안에는 가린다. 초점이 맞는 카메라로 바꿔 켜면 영상이 끊겼다 나와 깜박인다 */}
          <video ref={videoRef} muted playsInline aria-hidden="true" className={cn("size-full object-cover", state.kind !== "scanning" && "opacity-0")} />
          <canvas ref={frameRef} aria-hidden="true" className={cn("absolute inset-0 size-full object-cover", !still && "opacity-0")} />
          {state.kind === "scanning" || still ? (
            <>
              <div
                aria-hidden="true"
                className={cn("absolute inset-x-[8%] inset-y-[22%] rounded-lg border-3 shadow-[0_0_0_999px_rgb(0_0_0/0.5)]", still ? "border-[#3ddc97]" : "border-white")}
              />
              <p aria-hidden="true" className="absolute inset-x-0 bottom-[5%] px-2 text-center text-sm font-semibold text-white">
                {state.kind === "scanning" ? STATUS.scanning : state.kind === "looking" || (state.kind === "found" && state.waited) ? STATUS.looking : ""}
              </p>
            </>
          ) : scanned !== null ? (
            <div aria-hidden="true" className="absolute inset-0 flex flex-col items-center justify-center px-5 text-center text-white">
              <CircleCheck className="size-14 text-[#8fe3bd]" />
              <p className="mt-2 text-xl font-extrabold">{READ}</p>
              <p className="mt-0.5 text-[17px] font-semibold tabular-nums">{scanned}</p>
              {/* 안내가 바뀌어도 체크 표시와 번호는 움직이지 않는다 */}
              <p className="mt-2 h-5 text-sm">{state.kind === "read" ? "" : STATUS[state.kind as keyof typeof STATUS]}</p>
            </div>
          ) : (
            <p aria-hidden="true" className="absolute inset-0 grid place-items-center px-5 text-center text-[15px] font-semibold text-white">
              {result || cameraOff ? "" : STATUS[state.kind as keyof typeof STATUS]}
            </p>
          )}
        </div>
        {result ? (
          <Notice icon={SearchX}>
            <h2 ref={resultRef} id={RESULT_ID} tabIndex={-1} aria-describedby={`${RESULT_ID}-body`} className="text-[17px] font-bold text-foreground focus:outline-none">
              {result.title}
            </h2>
            <p id={`${RESULT_ID}-body`} className="mt-1.5">
              <span className="block font-semibold text-foreground tabular-nums">{result.code}</span>
              {result.body}
            </p>
            <Actions>
              {result.problem === "error" ? (
                <>
                  <Button type="button" size="lg" onClick={() => act((scanner) => scanner.look(result.code))}>
                    다시 시도
                  </Button>
                  <Button type="button" size="lg" variant="outline" onClick={() => act((scanner) => scanner.start())}>
                    다시 스캔
                  </Button>
                </>
              ) : (
                <Button type="button" size="lg" onClick={() => act((scanner) => scanner.start())}>
                  다시 스캔
                </Button>
              )}
              <SearchLink regionCode={regionCode} />
            </Actions>
          </Notice>
        ) : null}
        {cameraOff ? (
          <Notice icon={CameraOff}>
            <h2 className="text-[17px] font-bold text-foreground">{cameraOff.title}</h2>
            <p className="mt-1.5">{cameraOff.body}</p>
            <Actions>
              <Button
                type="button"
                size="lg"
                // 받지 못한 스크립트와 CSP는 문서를 새로 읽어야 바뀐다
                onClick={() => (cameraOff.problem === "decoder" ? window.location.reload() : act((scanner) => scanner.start()))}
              >
                다시 시도
              </Button>
              <SearchLink regionCode={regionCode} />
            </Actions>
          </Notice>
        ) : null}
      </div>

      <p className="mt-2.5 flex items-start gap-1.5 text-[13px] text-muted-foreground">
        <ShieldCheck aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-primary" />
        카메라 영상은 이 기기 안에서만 읽고, 보내거나 저장하지 않아요.
      </p>

      <ManualForm busy={looking} onSubmit={(code) => act((scanner) => scanner.look(code))} />
      {result || cameraOff ? null : (
        <div className="mt-4 text-center">
          <SearchLink regionCode={regionCode} />
        </div>
      )}
    </div>
  );
}

const READ = "찍었어요";
const STATUS = {
  starting: "카메라를 준비하고 있어요. 권한을 물으면 허용해 주세요.",
  scanning: "바코드를 네모 안에 맞춰 주세요.",
  paused: "카메라를 잠시 껐어요.",
  looking: "상품을 찾고 있어요.",
  found: "상품을 여는 중이에요.",
};

function ManualForm({ busy, onSubmit }: { busy: boolean; onSubmit: (code: string) => void }) {
  const [value, setValue] = useState("");
  const [wrong, setWrong] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const text = lookupText("invalid");
  return (
    <form
      noValidate
      className="mt-6 border-t pt-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (busy) return;
        const code = codeFromInput(value);
        setWrong(code === null);
        if (code === null) inputRef.current?.focus();
        else onSubmit(code);
      }}
    >
      <label htmlFor="scan-code" className="text-[17px] font-bold">
        번호 직접 입력
      </label>
      <div className="mt-2 flex gap-2">
        <input
          ref={inputRef}
          id="scan-code"
          type="text"
          inputMode="numeric"
          enterKeyHint="search"
          autoComplete="off"
          placeholder="바코드 아래 숫자"
          value={value}
          onChange={(event) => {
            setValue(event.target.value);
            setWrong(false);
          }}
          aria-invalid={wrong || undefined}
          aria-describedby="scan-code-note"
          className={cn("h-12 w-full min-w-0 rounded-lg border bg-surface px-3.5 text-base font-medium tabular-nums placeholder:text-muted-foreground", wrong && "border-red-700")}
        />
        <Button type="submit" size="lg" className="h-12" aria-disabled={busy}>
          찾기
        </Button>
      </div>
      <p id="scan-code-note" aria-live="polite" className="mt-1.5 text-[13px] font-semibold text-red-700">
        {wrong ? `${text.title}. ${text.body}` : ""}
      </p>
    </form>
  );
}

function SearchLink({ regionCode }: { regionCode: string }) {
  return (
    <Button asChild variant="outline" size="lg">
      <NameSearchLink regionCode={regionCode} replace>
        상품 이름으로 검색
      </NameSearchLink>
    </Button>
  );
}

function Notice({ icon: Icon, children }: { icon: typeof SearchX; children: React.ReactNode }) {
  return (
    <div className="rounded-lg border px-4 py-8 text-center text-sm text-muted-foreground">
      <Icon aria-hidden="true" className="mx-auto mb-2.5 size-9 text-primary" strokeWidth={1.75} />
      {children}
    </div>
  );
}

function Actions({ children }: { children: React.ReactNode }) {
  return <div className="mt-5 flex flex-wrap justify-center gap-2">{children}</div>;
}
