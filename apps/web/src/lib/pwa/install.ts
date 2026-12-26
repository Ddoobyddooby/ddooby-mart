/** 앱 설치. 브라우저가 주는 설치 창(beforeinstallprompt)을 맡아 두었다가 설정 화면의 버튼에서만 띄운다. */

type InstallPrompt = Event & { prompt: () => Promise<unknown>; userChoice: Promise<{ outcome: "accepted" | "dismissed" }> };
/** prompt: 설치 창을 띄울 수 있음. ios·menu: 방법을 글로 안내. installed: 앱으로 보고 있거나 방금 설치함 */
export type InstallWay = "installed" | "prompt" | "ios" | "menu";

let saved: InstallPrompt | null = null;
let installed = false;
const listeners = new Set<() => void>();
const changed = () => listeners.forEach((listener) => listener());

/** 소비자 화면이 열릴 때 한 번. 이벤트는 설정 화면에 들어오기 전에 온다. */
export function watchInstall(): () => void {
  const onPrompt = (event: Event) => {
    event.preventDefault(); // 브라우저가 다른 화면에서 스스로 안내를 띄우지 않게 한다
    saved = event as InstallPrompt;
    changed();
  };
  const onInstalled = () => {
    saved = null;
    installed = true;
    changed();
  };
  window.addEventListener("beforeinstallprompt", onPrompt);
  window.addEventListener("appinstalled", onInstalled);
  return () => {
    window.removeEventListener("beforeinstallprompt", onPrompt);
    window.removeEventListener("appinstalled", onInstalled);
  };
}

export function onInstallChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** iPadOS의 Safari는 자신을 Mac이라고 알린다. 터치가 되는 Mac은 없다. */
export const isIos = ({ userAgent, maxTouchPoints }: Pick<Navigator, "userAgent" | "maxTouchPoints">) =>
  /iPhone|iPad|iPod/.test(userAgent) || (/Macintosh/.test(userAgent) && maxTouchPoints > 1);

export function installWay(): InstallWay {
  const standalone = window.matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true;
  return installed || standalone ? "installed" : saved ? "prompt" : isIos(navigator) ? "ios" : "menu";
}

/** 브라우저의 설치 창을 띄운다. 한 번 쓴 이벤트는 다시 쓸 수 없다. */
export async function openInstallPrompt(): Promise<void> {
  const event = saved;
  if (!event) return;
  try {
    await event.prompt();
    await event.userChoice;
  } catch {
    // 이미 쓴 이벤트: 아래에서 버리고 글 안내로 바뀐다
  }
  if (saved === event) saved = null;
  changed();
}
