import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { prepareZXingModule, writeBarcode, type WriterOptions } from "zxing-wasm/writer";
import { beforeAll, describe, expect, it } from "vitest";

import { codeFromScan } from "./barcode";
import { loadDecoder } from "./decoder";

const require = createRequire(import.meta.url);
function wasm(path: string): ArrayBuffer {
  const file = readFileSync(require.resolve(path));
  return file.buffer.slice(file.byteOffset, file.byteOffset + file.byteLength) as ArrayBuffer;
}

/** 만든 바코드를 카메라 프레임과 같은 RGBA 화소로 바꾼다. */
async function frame(text: string, format: WriterOptions["format"]): Promise<ImageData> {
  const { symbol, error } = await writeBarcode(text, { format });
  if (error) throw new Error(error);
  const [zoom, margin, rows] = [3, 45, 120];
  const width = symbol.width * zoom + margin * 2;
  const height = rows + margin * 2;
  const data = new Uint8ClampedArray(width * height * 4).fill(255);
  for (let y = margin; y < margin + rows; y++) {
    for (let x = 0; x < symbol.width * zoom; x++) {
      if (symbol.data[Math.floor(x / zoom)] === 0) data.fill(0, (y * width + x + margin) * 4, (y * width + x + margin) * 4 + 3);
    }
  }
  return { data, width, height, colorSpace: "srgb" } as ImageData;
}

/** 배경색 위에서 살짝 기울고 흐린 바코드. 기본 이진화만으로는 읽지 못하는 조건이다. */
async function tilted(text: string): Promise<ImageData> {
  const { symbol } = await writeBarcode(text, { format: "EAN13" });
  const [width, height, zoom, angle, blur, background] = [640, 480, 2.4, -0.06, 3, 134];
  const data = new Uint8ClampedArray(width * height * 4).fill(255);
  const [cos, sin, bars] = [Math.cos(angle), Math.sin(angle), symbol.width];
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      let sum = 0;
      for (const offset of [-0.33, 0, 0.33]) {
        const [dx, dy] = [x - 0.5 + offset * blur - width / 2, y + 0.5 - height / 2];
        const [bar, row] = [(dx * cos + dy * sin) / zoom + bars / 2, Math.abs(dy * cos - dx * sin) / zoom];
        const outside = row > 30 || bar < -10 || bar > bars + 10;
        sum += outside ? background : row <= 24 && bar >= 0 && bar < bars && symbol.data[Math.floor(bar)] === 0 ? 20 : 255;
      }
      data.fill(sum / 3, (y * width + x) * 4, (y * width + x) * 4 + 3);
    }
  }
  return { data, width, height, colorSpace: "srgb" } as ImageData;
}

describe("실제 해독(zxing-wasm 3.1.9)", () => {
  beforeAll(() => prepareZXingModule({ overrides: { wasmBinary: wasm("zxing-wasm/writer/zxing_writer.wasm") } }));
  const load = () => loadDecoder(() => ({ wasmBinary: wasm("zxing-wasm/reader/zxing_reader.wasm") }));

  it.each([
    ["EAN13", "8801043014809", "8801043014809"],
    ["EAN8", "96385074", "96385074"],
    ["UPCA", "036000291452", "036000291452"],
    ["UPCE", "04252614", "042100005264"],
  ] as const)("%s %s → %s", async (format, text, code) => {
    const decoded = await (await load())(await frame(text, format));
    expect(decoded && codeFromScan(decoded)).toBe(code);
  });

  it("기본 방식이 놓치는 프레임도 고정 문턱값으로 읽는다", async () => {
    const image = await tilted("8801043014809");
    const decode = await load();
    const { readBarcodes } = await import("zxing-wasm/reader");
    expect(await readBarcodes(image, { formats: ["EAN13"] })).toEqual([]);
    expect(await decode(image)).toEqual({ format: "EAN13", text: "8801043014809" });
  });

  it("다른 형식과 빈 화면은 읽지 않는다", async () => {
    const decode = await load();
    expect(await decode(await frame("8801043014809", "Code128"))).toBeNull();
    const blank = { data: new Uint8ClampedArray(200 * 100 * 4).fill(255), width: 200, height: 100, colorSpace: "srgb" } as ImageData;
    expect(await decode(blank)).toBeNull();
  });
});
