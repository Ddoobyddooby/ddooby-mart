/** zxing-wasm(reader) 불러오기. 스캔 화면이 카메라를 켤 때만 받는다. */
import type { ReaderOptions, ZXingModuleOverrides } from "zxing-wasm/reader";

export type Decoded = { format: string; text: string };
export type Decode = (image: ImageData) => Promise<Decoded | null>;

const OPTIONS: ReaderOptions = { formats: ["EAN13", "EAN8", "UPCA", "UPCE"], maxNumberOfSymbols: 1 };

/** 라이브러리 기본값은 외부 CDN이다. 빌드에 포함된 같은 버전의 파일을 같은 출처에서 받는다. */
const sameOrigin = (): ZXingModuleOverrides => {
  const url = new URL("zxing-wasm/reader/zxing_reader.wasm", import.meta.url).href;
  return { locateFile: () => url };
};

let ready: Promise<Decode> | null = null;

export function loadDecoder(overrides: () => ZXingModuleOverrides = sameOrigin): Promise<Decode> {
  ready ??= load(overrides()).catch((error: unknown) => {
    ready = null;
    throw error;
  });
  return ready;
}

async function load(overrides: ZXingModuleOverrides): Promise<Decode> {
  const { prepareZXingModule, readBarcodes } = await import("zxing-wasm/reader");
  await prepareZXingModule({ overrides, fireImmediately: true });
  return async (image) => {
    // 기본 방식은 배경색이 섞이거나 막대가 가늘면 놓치는 때가 있어 고정 문턱값으로 한 번 더 읽는다(한 번에 수 ms)
    let [found] = await readBarcodes(image, OPTIONS);
    if (!found) [found] = await readBarcodes(image, { ...OPTIONS, binarizer: "FixedThreshold" });
    return found?.isValid ? { format: found.format, text: found.text } : null;
  };
}
