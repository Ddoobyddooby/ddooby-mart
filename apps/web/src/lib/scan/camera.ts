/** 카메라 열기·끄기와 오류 분류. 켠 카메라는 signal이 취소되면 반드시 꺼진다. */

export type CameraProblem = "denied" | "none" | "busy" | "unsupported" | "decoder" | "unknown";

export class ScanError extends Error {
  constructor(readonly problem: CameraProblem) {
    super(problem);
  }
}

/** getUserMedia·play가 던지는 DOMException 이름으로 가른다. */
export function cameraProblem(error: unknown): CameraProblem {
  if (error instanceof ScanError) return error.problem;
  switch ((error as { name?: unknown } | null)?.name) {
    case "NotAllowedError":
    case "SecurityError":
      return "denied";
    case "NotFoundError":
    case "OverconstrainedError":
      return "none";
    case "NotReadableError":
    case "AbortError":
      return "busy";
    case "NotSupportedError":
      return "unsupported";
    default:
      return "unknown";
  }
}

const SIZE = { width: { ideal: 1280 }, height: { ideal: 720 } };
const BACK: MediaTrackConstraints = { facingMode: { ideal: "environment" } };
const exactly = (deviceId: string): MediaTrackConstraints => ({ deviceId: { exact: deviceId } });

/** settings는 초점이 고정된 카메라도 continuous라고 하므로 capabilities로만 판단한다(실기기 확인). 모르면 undefined. */
function focusModes(track: MediaStreamTrack): string[] | undefined {
  return (track.getCapabilities?.() as { focusMode?: string[] } | undefined)?.focusMode;
}
const hasAutoFocus = (track: MediaStreamTrack) => focusModes(track)?.includes("continuous") ?? false;
const isFixedFocus = (track: MediaStreamTrack) => Boolean(focusModes(track)?.length) && !hasAutoFocus(track);

/** 방향을 알려 주면 그 값을 믿고, 없을 때만 이름을 본다. */
function facesBack(device: MediaDeviceInfo): boolean {
  const facing = (device as Partial<InputDeviceInfo>).getCapabilities?.().facingMode;
  return facing?.length ? facing.includes("environment") : /\b(back|rear)\b/i.test(device.label);
}

type Video = Pick<HTMLVideoElement, "srcObject" | "play">;
/** 고른 카메라. 문서가 살아 있는 동안만 기억한다 */
type Memory = { deviceId: string | null };
type Env = { mediaDevices?: Pick<MediaDevices, "getUserMedia" | "enumerateDevices">; secure: boolean; memory: Memory };
const memory: Memory = { deviceId: null };

/**
 * 뒤쪽 카메라를 켠다. 브라우저가 초점이 고정된 카메라(초광각 등)를 주면 바코드가 흐려 읽지 못하므로
 * 자동 초점이 되는 다른 뒤쪽 카메라로 바꾼다. 휴대폰은 두 카메라를 함께 열지 못해 먼저 끄고 다음을 연다.
 */
export async function openCamera(
  video: Video,
  signal: AbortSignal,
  onLost: () => void,
  env: Env = { mediaDevices: navigator.mediaDevices, secure: window.isSecureContext, memory },
): Promise<void> {
  const devices = env.mediaDevices;
  if (!env.secure || !devices?.getUserMedia) throw new ScanError("unsupported");

  /** 켜서 영상에 잇는다. 그사이 취소됐으면 끄고 null. */
  const open = async (choice: MediaTrackConstraints) => {
    const stream = await devices.getUserMedia({ audio: false, video: { ...choice, ...SIZE } });
    let stopped = false;
    const stop = () => {
      stopped = true;
      signal.removeEventListener("abort", stop);
      for (const track of stream.getTracks()) track.stop();
      if (video.srcObject === stream) video.srcObject = null;
    };
    // 권한 창이 떠 있는 동안 화면을 떠났다
    if (signal.aborted) {
      stop();
      return null;
    }
    signal.addEventListener("abort", stop, { once: true });
    // 다른 앱이 가져가거나 권한을 거두면 온다. 우리가 끈 카메라는 빼앗긴 것이 아니다
    for (const track of stream.getTracks()) track.addEventListener("ended", () => stopped || onLost(), { once: true });
    video.srcObject = stream;
    try {
      await video.play();
    } catch (error) {
      stop();
      throw error;
    }
    return signal.aborted ? null : { track: stream.getTracks()[0]!, stop };
  };

  if (env.memory.deviceId) {
    try {
      await open(exactly(env.memory.deviceId));
      return;
    } catch (error) {
      // 권한 거부는 다른 카메라도 같다. 두 번 묻지 않는다
      if (signal.aborted || cameraProblem(error) === "denied") throw error;
      env.memory.deviceId = null;
    }
  }

  const first = await open(BACK);
  const firstId = first?.track.getSettings?.().deviceId;
  if (!first || !firstId || !isFixedFocus(first.track)) return;
  // 이름은 카메라가 켜져 있을 때만 주는 브라우저가 있어 끄기 전에 읽는다
  const others = (await devices.enumerateDevices().catch(() => [])).filter(
    (device) => device.kind === "videoinput" && device.deviceId && device.deviceId !== firstId && facesBack(device),
  );
  if (signal.aborted || others.length === 0) return;

  first.stop();
  let failed = false;
  for (const { deviceId } of others) {
    try {
      const next = await open(exactly(deviceId));
      if (!next) return;
      if (hasAutoFocus(next.track) && next.track.getSettings().facingMode !== "user") {
        env.memory.deviceId = deviceId;
        return;
      }
      next.stop();
    } catch {
      if (signal.aborted) return;
      failed = true;
    }
  }
  // 잠시 못 연 것일 수 있으면 기억하지 않아 다음 스캔에서 다시 고른다
  if ((await open(exactly(firstId))) && !failed) env.memory.deviceId = firstId;
}

const MAX_WIDTH = 960;

/** 화면에 보이는 영역(object-fit: cover)만 읽는다. 네모 밖의 다른 바코드를 읽지 않고, 큰 영상은 줄여 빨리 읽는다. */
export function visibleArea(video: { width: number; height: number }, box: { width: number; height: number }) {
  const scale = Math.max(box.width / video.width, box.height / video.height);
  const width = Math.min(video.width, box.width / scale);
  const height = Math.min(video.height, box.height / scale);
  const shrink = Math.min(1, MAX_WIDTH / width);
  return {
    x: (video.width - width) / 2,
    y: (video.height - height) / 2,
    width,
    height,
    outWidth: Math.round(width * shrink),
    outHeight: Math.round(height * shrink),
  };
}

/**
 * 지금 프레임을 canvas에 그려 읽는다. canvas에는 마지막으로 읽은 프레임이 화면에 보이던 구도 그대로 남아,
 * 해독한 뒤 그대로 보여 줄 수 있다. 다 쓰면 clear로 지운다.
 */
export function createGrabber(video: HTMLVideoElement, canvas: HTMLCanvasElement) {
  const context = canvas.getContext("2d", { willReadFrequently: true });
  /** 아직 그림이 없으면 null */
  const grab = (): ImageData | null => {
    if (!context || video.readyState < video.HAVE_CURRENT_DATA || !video.videoWidth || !video.clientWidth || !video.clientHeight) return null;
    const area = visibleArea(
      { width: video.videoWidth, height: video.videoHeight },
      { width: video.clientWidth, height: video.clientHeight },
    );
    // 크기를 다시 넣으면 캔버스를 새로 만들므로 바뀔 때만 넣는다
    if (canvas.width !== area.outWidth) canvas.width = area.outWidth;
    if (canvas.height !== area.outHeight) canvas.height = area.outHeight;
    context.drawImage(video, area.x, area.y, area.width, area.height, 0, 0, area.outWidth, area.outHeight);
    return context.getImageData(0, 0, area.outWidth, area.outHeight);
  };
  const clear = () => void (canvas.width = canvas.height = 0);
  clear();
  return { grab, clear, hasFrame: () => canvas.width > 0 && canvas.height > 0 };
}
