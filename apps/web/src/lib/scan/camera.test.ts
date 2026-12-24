import { describe, expect, it, vi } from "vitest";

import { ScanError, cameraProblem, openCamera, visibleArea } from "./camera";

function fakeStream() {
  const tracks = [0, 1].map(() => Object.assign(new EventTarget(), { stop: vi.fn() }));
  return { tracks, stream: { getTracks: () => tracks } as unknown as MediaStream, stopped: () => tracks.every((t) => t.stop.mock.calls.length > 0) };
}
const fakeVideo = (play = async () => {}) => ({ srcObject: null as MediaProvider | null, play });

const env = (getUserMedia: MediaDevices["getUserMedia"]) => ({
  mediaDevices: { getUserMedia, enumerateDevices: async () => [] },
  secure: true,
  memory: { deviceId: null as string | null },
});

describe("openCamera", () => {
  it("뒤쪽 카메라를 우선 요청하고 소리는 요청하지 않는다", async () => {
    const { stream } = fakeStream();
    const getUserMedia = vi.fn(async (constraints?: MediaStreamConstraints) => (void constraints, stream));
    await openCamera(fakeVideo(), new AbortController().signal, vi.fn(), env(getUserMedia));
    expect(getUserMedia.mock.calls[0]![0]).toMatchObject({ audio: false, video: { facingMode: { ideal: "environment" } } });
  });

  it("취소하면 모든 track을 끄고 영상을 뗀다", async () => {
    const camera = fakeStream();
    const video = fakeVideo();
    const run = new AbortController();
    await openCamera(video, run.signal, vi.fn(), env(async () => camera.stream));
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
    const opening = openCamera(video, run.signal, vi.fn(), env(getUserMedia));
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
    await openCamera(video, a.signal, vi.fn(), env(async () => first.stream));
    await openCamera(video, b.signal, vi.fn(), env(async () => second.stream));
    a.abort();
    expect([first.stopped(), second.stopped()]).toEqual([true, false]);
    expect(video.srcObject).toBe(second.stream);
  });

  it("카메라를 빼앗기면 알린다", async () => {
    const { stream, tracks } = fakeStream();
    const onLost = vi.fn();
    await openCamera(fakeVideo(), new AbortController().signal, onLost, env(async () => stream));
    tracks[0]!.dispatchEvent(new Event("ended"));
    expect(onLost).toHaveBeenCalledTimes(1);
  });

  it("HTTPS가 아니거나 getUserMedia가 없으면 권한을 묻지 않고 지원하지 않는다고 한다", async () => {
    const getUserMedia = vi.fn();
    for (const blocked of [{ ...env(getUserMedia), secure: false }, { ...env(getUserMedia), mediaDevices: undefined }]) {
      await expect(openCamera(fakeVideo(), new AbortController().signal, vi.fn(), blocked)).rejects.toMatchObject({ problem: "unsupported" });
    }
    expect(getUserMedia).not.toHaveBeenCalled();
  });
});

type Lens = { id: string; facing?: "user" | "environment"; focus?: string[]; label?: string; broken?: string; silent?: boolean };
// 갤럭시 A16의 실제 조합과 순서. facingMode로는 초점이 고정된 2번이 켜진다
const FIXED: Lens = { id: "2", facing: "environment", focus: ["manual"] };
const AUTO: Lens = { id: "0", facing: "environment", focus: ["manual", "continuous"] };
const GALAXY: Lens[] = [{ id: "1", facing: "user", focus: ["manual", "continuous"] }, { id: "3", facing: "user", focus: ["manual"] }, FIXED, AUTO];

/**
 * 한 번에 하나만 열리는 휴대폰. `cancelAt`번째 요청이 답하기 직전에, `cancelOnPlay`번째 재생 중에 취소한다.
 * `unplayable` 카메라는 켜지지만 재생되지 않는다.
 */
function phone(lenses: Lens[], { cancelAt = 0, cancelOnPlay = 0, cancelOnList = false, listFails = false, firstId = "2", unplayable = "" } = {}) {
  const run = new AbortController();
  const opened: string[] = [];
  const tracks: (EventTarget & { live: boolean; id: string })[] = [];
  const live = () => tracks.filter((t) => t.live).map((t) => t.id);
  const getUserMedia = async (constraints?: MediaStreamConstraints) => {
    const wanted = (constraints!.video as { deviceId?: { exact: string } }).deviceId?.exact ?? firstId;
    opened.push(wanted);
    if (opened.length === cancelAt) run.abort();
    const lens = lenses.find((l) => l.id === wanted);
    if (!lens) throw new DOMException("", "OverconstrainedError");
    if (lens.broken || live().length > 0) throw new DOMException("", lens.broken ?? "NotReadableError");
    const track = Object.assign(new EventTarget(), {
      id: lens.id,
      live: true,
      stop() {
        // 브라우저는 stop()에 ended를 보내지 않지만, 보내더라도 빼앗김이 아니어야 한다
        if (!this.live) return;
        this.live = false;
        (this as unknown as EventTarget).dispatchEvent(new Event("ended"));
      },
      // 초점이 고정돼도 settings는 continuous라고 한다
      getSettings: () => ({ deviceId: lens.id, facingMode: lens.facing, focusMode: "continuous" }),
      getCapabilities: () => (lens.focus ? { focusMode: lens.focus } : {}),
    });
    tracks.push(track);
    return { getTracks: () => [track] } as unknown as MediaStream;
  };
  const enumerateDevices = async () => {
    if (cancelOnList) run.abort();
    if (listFails) throw new DOMException("", "InvalidStateError");
    return lenses.map((l) => ({
      kind: "videoinput",
      deviceId: l.id,
      label: l.label ?? "",
      getCapabilities: () => (l.facing && !l.silent ? { facingMode: [l.facing] } : {}),
    })) as unknown as MediaDeviceInfo[];
  };
  const setting = { mediaDevices: { getUserMedia, enumerateDevices }, secure: true, memory: { deviceId: null as string | null } };
  const onLost = vi.fn();
  let played = 0;
  const video = fakeVideo(async () => {
    if (++played === cancelOnPlay) run.abort();
    if (live()[0] === unplayable) throw new DOMException("", "AbortError");
  });
  return { run, opened, live, tracks, onLost, video, memory: setting.memory, open: (signal = run.signal) => openCamera(video, signal, onLost, setting) };
}

describe("자동 초점 카메라 고르기", () => {
  it("초점이 고정된 뒤쪽 카메라면 끄고 자동 초점 뒤쪽 카메라로 바꾼다", async () => {
    const t = phone(GALAXY);
    await t.open();
    expect([t.opened, t.live()]).toEqual([["2", "0"], ["0"]]);
    expect((t.video.srcObject as MediaStream).getTracks()[0]!.id).toBe("0");
    expect(t.onLost).not.toHaveBeenCalled();
    t.run.abort();
    expect([t.live(), t.video.srcObject]).toEqual([[], null]);
    expect(t.onLost).not.toHaveBeenCalled();
  });

  it("바꾼 카메라를 빼앗기면 알린다", async () => {
    const t = phone(GALAXY);
    await t.open();
    t.tracks[1]!.dispatchEvent(new Event("ended"));
    expect(t.onLost).toHaveBeenCalledTimes(1);
  });

  it("자동 초점이 되면 바꾸지 않는다", async () => {
    const t = phone(GALAXY, { firstId: "0" });
    await t.open();
    expect(t.opened).toEqual(["0"]);
  });

  it("다른 뒤쪽 카메라가 없으면 켜 둔 것을 그대로 쓴다. 앞쪽으로 바꾸지 않는다", async () => {
    for (const lenses of [[FIXED], GALAXY.slice(0, 3)]) {
      const t = phone(lenses);
      await t.open();
      expect([t.opened, t.live()]).toEqual([["2"], ["2"]]);
    }
  });

  it("다른 뒤쪽 카메라도 고정이면 처음 카메라로 돌아가고 다음에는 바로 연다", async () => {
    const t = phone([FIXED, { ...FIXED, id: "4" }]);
    await t.open();
    expect([t.opened, t.live()]).toEqual([["2", "4", "2"], ["2"]]);
    t.run.abort();
    await t.open(new AbortController().signal);
    expect(t.opened.slice(3)).toEqual(["2"]);
  });

  it("다른 카메라를 못 열면 처음 카메라로 돌아가고, 기억하지 않아 다음에 다시 고른다", async () => {
    const t = phone([FIXED, { ...AUTO, broken: "NotReadableError" }]);
    await t.open();
    expect([t.opened, t.live(), t.memory.deviceId]).toEqual([["2", "0", "2"], ["2"], null]);
    expect(t.onLost).not.toHaveBeenCalled();
  });

  it("고르는 어느 단계에서 취소돼도 남는 track이 없고 더 열지 않는다", async () => {
    const lenses = [FIXED, { ...FIXED, id: "4" }];
    for (const cancelAt of [1, 2, 3]) {
      const t = phone(lenses, { cancelAt });
      await t.open();
      expect([t.opened.length, t.live(), t.video.srcObject, t.memory.deviceId]).toEqual([cancelAt, [], null, null]);
      expect(t.onLost).not.toHaveBeenCalled();
    }
    const listing = phone(GALAXY, { cancelOnList: true });
    await listing.open();
    expect([listing.opened, listing.live()]).toEqual([["2"], []]);
    // 두 번째 카메라가 취소와 함께 실패해도 처음 카메라를 다시 켜지 않는다
    const failing = phone([FIXED, { ...AUTO, broken: "NotReadableError" }], { cancelAt: 2 });
    await failing.open();
    expect([failing.opened, failing.live()]).toEqual([["2", "0"], []]);
  });

  it("재생을 기다리는 동안 취소되면 기억하지 않고 더 열지 않는다", async () => {
    for (const cancelOnPlay of [1, 2]) {
      const t = phone([...GALAXY, { ...FIXED, id: "4" }], { cancelOnPlay });
      await t.open();
      expect([t.opened, t.live(), t.video.srcObject, t.memory.deviceId]).toEqual([["2", "0"].slice(0, cancelOnPlay), [], null, null]);
    }
  });

  it("재생하지 못한 카메라는 끄고 다음 카메라를 연다", async () => {
    const t = phone([FIXED, { ...AUTO, id: "4" }, AUTO], { unplayable: "4" });
    await t.open();
    expect([t.opened, t.live(), t.memory.deviceId]).toEqual([["2", "4", "0"], ["0"], "0"]);
    // 처음 카메라를 재생하지 못하면 알리고, 켜 둔 채 두지 않는다
    const first = phone(GALAXY, { unplayable: "2" });
    await expect(first.open()).rejects.toMatchObject({ name: "AbortError" });
    expect([first.opened, first.live(), first.video.srcObject]).toEqual([["2"], [], null]);
  });

  it("카메라 목록을 읽지 못하면 켜 둔 카메라를 그대로 쓴다", async () => {
    const t = phone(GALAXY, { listFails: true });
    await t.open();
    expect([t.opened, t.live()]).toEqual([["2"], ["2"]]);
  });

  it("못 연 기억은 지운다. 다음 스캔은 처음 카메라부터 연다", async () => {
    const t = phone(GALAXY, { firstId: "0" });
    t.memory.deviceId = "없어진 카메라";
    await t.open();
    t.run.abort();
    await t.open(new AbortController().signal);
    expect([t.opened, t.memory.deviceId]).toEqual([["없어진 카메라", "0", "0"], null]);
  });

  it("고른 카메라를 기억해 다시 스캔할 때 한 번만 연다", async () => {
    const t = phone(GALAXY);
    await t.open();
    t.run.abort();
    await t.open(new AbortController().signal);
    expect([t.opened, t.live()]).toEqual([["2", "0", "0"], ["0"]]);
  });

  it("기억한 카메라를 못 열면 처음부터 고른다. 권한 거부면 다시 묻지 않는다", async () => {
    const gone = phone(GALAXY);
    gone.memory.deviceId = "없어진 카메라";
    await gone.open();
    expect([gone.opened, gone.live(), gone.memory.deviceId]).toEqual([["없어진 카메라", "2", "0"], ["0"], "0"]);

    const denied = phone([FIXED, { ...AUTO, broken: "NotAllowedError" }]);
    denied.memory.deviceId = "0";
    await expect(denied.open()).rejects.toMatchObject({ name: "NotAllowedError" });
    expect(denied.opened).toEqual(["0"]);
  });

  it("초점 능력을 알려 주지 않으면 그대로 쓴다", async () => {
    const t = phone([{ id: "2", facing: "environment" }, AUTO]);
    await t.open();
    expect([t.opened, t.live()]).toEqual([["2"], ["2"]]);
    // getCapabilities·getSettings가 아예 없는 브라우저
    const { stream } = fakeStream();
    const getUserMedia = vi.fn(async () => stream);
    await openCamera(fakeVideo(), new AbortController().signal, vi.fn(), env(getUserMedia));
    expect(getUserMedia).toHaveBeenCalledTimes(1);
  });

  it("방향을 모를 때만 이름을 보고, 열어 보니 앞쪽이면 쓰지 않는다", async () => {
    const named = phone([FIXED, { ...AUTO, id: "8", facing: undefined, label: "camera 8, facing front" }, { ...AUTO, facing: undefined, label: "camera 0, facing back" }]);
    await named.open();
    expect([named.opened, named.live()]).toEqual([["2", "0"], ["0"]]);
    const misnamed = { ...AUTO, facing: "user" as const, label: "camera 0, facing back" };
    const told = phone([FIXED, misnamed]);
    await told.open();
    expect(told.opened).toEqual(["2"]);
    const silent = phone([FIXED, { ...misnamed, silent: true }]);
    await silent.open();
    expect([silent.opened, silent.live()]).toEqual([["2", "0", "2"], ["2"]]);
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
