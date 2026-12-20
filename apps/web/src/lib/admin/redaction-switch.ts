/**
 * 가림 편집기 사이 전환·닫기 판단(순수 함수).
 * - 저장·해제·다시 불러오는 중(busy)에는 어떤 경로로도 전환할 수 없다(전환 확인 창의 '버리고 옮기기' 포함)
 * - 저장 안 한 변경(dirty)이 있으면 먼저 묻는다
 */
export type EditorStatus = { dirty: boolean; busy: boolean };

export function switchDecision(status: EditorStatus, hasOpenEditor: boolean): "blocked" | "ask" | "switch" {
  if (status.busy) return "blocked";
  if (hasOpenEditor && status.dirty) return "ask";
  return "switch";
}
