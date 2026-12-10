/** "2026-12-10" → "2026.12.10". 날짜 문자열을 Date로 바꾸지 않아 시간대에 따라 하루가 밀리지 않는다. 형식이 틀리면 null. */
export function formatDateLabel(value: string): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  const [, y, m, d] = match;
  return `${y}.${m}.${d}`;
}
