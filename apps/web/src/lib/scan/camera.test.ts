import { describe, expect, it, vi } from "vitest";

import { ScanError, cameraProblem, openCamera, visibleArea } from "./camera";

function fakeStream() {
  const tracks = [0, 1].map(() => Object.assign(new EventTarget(), { stop: vi.fn() }));
  return { tracks, stream: { getTracks: () => tracks } as unknown as MediaStream, stopped: () => tracks.every((t) => t.stop.mock.calls.length > 0) };
}
const fakeVideo = (play = async () => {}) => ({ srcObject: null as MediaProvider | null, play });

describe("openCamera", () => {
  it("뒤쪽 카메라를 우선 요청하고 소리는 요청하지 않는다", async () => {
    const { stream } = fakeStream();
    const getUserMedia = vi.fn(async (constraints?: MediaStreamConstraints) => (void constraints, stream));
    await openCamera(fakeVideo(), new AbortController().signal, vi.fn(), { mediaDevices: { getUserMedia }, secure: true });
    expect(getUserMedia.mock.calls[0]![0]).toMatchObject({ audio: false, video: { facingMode: { ideal: "environment" } } });
  });

  it("취소하면 모든 track을 끄고 영상을 뗀다", async () => {
    const camera = fakeStream();
    const video = fakeVideo();
    const run = new AbortController();
    await openCamera(video, run.signal, vi.fn(), { mediaDevices: { getUserMedia: async () => camera.stream }, secure: true });
    expect(video.srcObject).toBe(camera.stream);
    expect(camera.stopped()).toBe(false);
    run.abort();
    expect(camera.stopped()).toBe(true);
    expect(video.srcObject).toBeNull();
  });

  it("권한 창이 떠 있는 동안 떠났다가 나중에 허용돼도 바로 끈다", async () => {
    const camera = fakeStream();
    const video = fakeVideo();
    const run = new AbortController();
    let allow!: (stream: MediaStream) => void;
    const getUserMedia = () => new Promise<MediaStream>((resolve) => (allow = resolve));
    const opening = openCamera(video, run.signal, vi.fn(), { mediaDevices: { getUserMedia }, secure: true });
    run.abort();
    allow(camera.stream);
    await opening;
    expect(camera.stopped()).toBe(true);
    expect(video.srcObject).toBeNull();
  });

  it("앞 실행의 취소가 새로 연결한 영상을 떼지 않는다(StrictMode)", async () => {
    const [first, second] = [fakeStream(), fakeStream()];
    const video = fakeVideo();
    const [a, b] = [new AbortController(), new AbortController()];
    await openCamera(video, a.signal, vi.fn(), { mediaDevices: { getUserMedia: async () => first.stream }, secure: true });
    await openCamera(video, b.signal, vi.fn(), { mediaDevices: { getUserMedia: async () => second.stream }, secure: true });
    a.abort();
    expect([first.stopped(), second.stopped()]).toEqual([true, false]);
    expect(video.srcObject).toBe(second.stream);
  });

  it("카메라를 빼앗기면 알린다", async () => {
    const { stream, tracks } = fakeStream();
    const onLost = vi.fn();
    await openCamera(fakeVideo(), new AbortController().signal, onLost, { mediaDevices: { getUserMedia: async () => stream }, secure: true });
    tracks[0]!.dispatchEvent(new Event("ended"));
    expect(onLost).toHaveBeenCalledTimes(1);
  });

  it("HTTPS가 아니거나 getUserMedia가 없으면 권한을 묻지 않고 지원하지 않는다고 한다", async () => {
    const getUserMedia = vi.fn();
    for (const env of [{ mediaDevices: { getUserMedia }, secure: false }, { mediaDevices: undefined, secure: true }]) {
      await expect(openCamera(fakeVideo(), new AbortController().signal, vi.fn(), env)).rejects.toMatchObject({ problem: "unsupported" });
    }
    expect(getUserMedia).not.toHaveBeenCalled();
  });
});

describe("cameraProblem", () => {
  it.each([
    ["NotAllowedError", "denied"],
    ["SecurityError", "denied"],
    ["NotFoundError", "none"],
    ["OverconstrainedError", "none"],
    ["NotReadableError", "busy"],
    ["AbortError", "busy"],
    ["NotSupportedError", "unsupported"],
    ["TypeError", "unknown"],
  ])("%s → %s", (name, problem) => expect(cameraProblem(new DOMException("", name))).toBe(problem));

  it("직접 만든 오류는 그대로", () => expect(cameraProblem(new ScanError("decoder"))).toBe("decoder"));
});

describe("visibleArea", () => {
  it("세로 영상에서 보이는 가운데만 읽는다", () => {
    expect(visibleArea({ width: 720, height: 1280 }, { width: 360, height: 270 })).toEqual({
      x: 0, y: 370, width: 720, height: 540, outWidth: 720, outHeight: 540,
    });
  });

  it("가로로 넓은 영상은 좌우를 자르고 960px로 줄인다", () => {
    expect(visibleArea({ width: 1920, height: 1080 }, { width: 400, height: 300 })).toEqual({
      x: 240, y: 0, width: 1440, height: 1080, outWidth: 960, outHeight: 720,
    });
  });
});
