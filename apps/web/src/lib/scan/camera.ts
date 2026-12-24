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

const CONSTRAINTS: MediaStreamConstraints = {
  audio: false,
  video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
};

type Video = Pick<HTMLVideoElement, "srcObject" | "play">;
type Env = { mediaDevices?: Pick<MediaDevices, "getUserMedia">; secure: boolean };

export async function openCamera(
  video: Video,
  signal: AbortSignal,
  onLost: () => void,
  env: Env = { mediaDevices: navigator.mediaDevices, secure: window.isSecureContext },
): Promise<void> {
  if (!env.secure || !env.mediaDevices?.getUserMedia) throw new ScanError("unsupported");
  const stream = await env.mediaDevices.getUserMedia(CONSTRAINTS);
  const stop = () => {
    for (const track of stream.getTracks()) track.stop();
    if (video.srcObject === stream) video.srcObject = null;
  };
  // 권한 창이 떠 있는 동안 화면을 떠났다
  if (signal.aborted) return stop();
  signal.addEventListener("abort", stop, { once: true });
  // 다른 앱이 가져가거나 권한을 거두면 온다. 우리가 부른 stop()에는 오지 않는다
  for (const track of stream.getTracks()) track.addEventListener("ended", onLost, { once: true });
  video.srcObject = stream;
  await video.play();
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

/** 지금 프레임. 아직 그림이 없으면 null. */
export function createGrabber(video: HTMLVideoElement): () => ImageData | null {
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d", { willReadFrequently: true });
  return () => {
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
}
