"use client";

import { useEffect, useId, useRef, useState } from "react";
import { SOURCE_LABELS } from "@/lib/consumer/offer-text";
import { dayRatio, dayTicks, dotsAt, priceScale, type Mark } from "@/lib/consumer/history-chart";
import { unitValue, type HistoryRecord, type PriceHistory } from "@/lib/consumer/price-history";
import { formatDateLabel } from "@/lib/date";
import { formatWon } from "@/lib/money";
import { cn } from "@/lib/utils";

/** 마트의 색과 모양. 이름이 늘 곁에 있어 화면 낭독에서는 뺀다. */
export function StoreMark({ mark, className }: { mark: Mark; className?: string }) {
  return (
    <svg aria-hidden="true" viewBox="-9 -9 18 18" className={cn("size-4 shrink-0", className)}>
      <MarkPath mark={mark} />
    </svg>
  );
}

function MarkPath({ mark }: { mark: Mark }) {
  return mark.hollow ? (
    <path d={mark.path} fill="#fff" stroke={mark.color} strokeWidth={2.5} strokeLinejoin="round" />
  ) : (
    // 흰 테두리가 겹친 점을 갈라 보이게 한다
    <path d={mark.path} fill={mark.color} stroke="#fff" strokeWidth={1.5} paintOrder="stroke" />
  );
}

/** 점의 이름·날짜·금액·출처를 한 줄로 */
function dotText(r: HistoryRecord, basis: PriceHistory["basis"]): string {
  const unit = unitValue(r.value, basis);
  const price = unit ? `${unit.per}당 ${unit.amount}` : `${formatWon(r.sale_price)}원`;
  return `${r.store_name}, ${formatDateLabel(r.observed_on)}, ${price}, ${SOURCE_LABELS[r.source_type]}`;
}

type Props = {
  page: PriceHistory;
  /** 지금 보이는 마트의 기록 */
  records: readonly HistoryRecord[];
  markFor: (storeId: string) => Mark;
  selected: string | null;
  /** 하나면 그 점을 골랐고, 여럿이면 겹쳐서 다시 골라야 한다. 빈 곳을 눌렀으면 비어 있다 */
  onPick: (priceIds: string[]) => void;
  onOpenRow: () => void;
};

/** 마트별 일반가의 점그래프. 관측하지 않은 날을 짐작하게 하지 않으려고 점을 잇지 않는다(T27 사용자 결정). */
export function HistoryChart({ page, records, markFor, selected, onPick, onOpenRow }: Props) {
  const uid = useId();
  const boxRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(350);
  useEffect(() => {
    // 다른 탭을 보는 동안 감춰진 그래프의 폭은 0이다
    const observer = new ResizeObserver(([entry]) => entry && entry.contentRect.width > 0 && setWidth(entry.contentRect.width));
    if (boxRef.current) observer.observe(boxRef.current);
    return () => observer.disconnect();
  }, []);

  const { from, to, basis } = page;
  // 마트를 좁혀도 축이 바뀌지 않게 전체 마트의 값으로 정한다
  const { lo, hi, ticks } = priceScale(page.records.filter((r) => r.on_chart).map((r) => Number(r.value)), basis ? 0.01 : 1);
  const height = width >= 500 ? 330 : 250;
  const box = { left: Math.max(34, ...ticks.map((t) => t.label.length * 6.8 + 18)), right: width - 26, top: 16, bottom: height - 32 };
  const xOf = (day: string) => box.left + dayRatio(day, from, to) * (box.right - box.left);
  const dots = records
    .filter((r) => r.on_chart)
    .map((r) => ({ id: r.price_id, record: r, x: xOf(r.observed_on), y: box.bottom - ((Number(r.value) - lo) / (hi - lo)) * (box.bottom - box.top) }))
    .reverse(); // 오래된 점부터: 왼쪽에서 오른쪽으로 옮겨 가고, 겹치면 최근 점이 위에 온다
  const current = dots.findIndex((d) => d.id === selected);
  const picked = dots[current];

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const last = dots.length - 1;
    const next = { ArrowRight: Math.min(current + 1, last), ArrowLeft: current < 0 ? last : Math.max(current - 1, 0), Home: 0, End: last }[event.key];
    if (next !== undefined) onPick([dots[next]!.id]);
    else if (event.key === "Escape" && picked) onPick([]);
    else if (event.key === "Enter" && picked) onOpenRow();
    else return;
    event.preventDefault();
  };

  return (
    // Tab은 그래프에 한 번만 멈추고 점은 화살표로 옮긴다
    <div
      ref={boxRef}
      role="listbox"
      tabIndex={0}
      aria-orientation="horizontal"
      aria-label={`마트별 일반가 그래프, 점 ${dots.length}개. 왼쪽과 오른쪽 화살표로 점을 고르고 Enter로 기록을 볼 수 있어요. 아래 날짜별 기록에도 같은 내용이 있어요.`}
      aria-activedescendant={picked ? `${uid}${picked.id}` : undefined}
      onKeyDown={onKeyDown}
      className="cursor-pointer rounded-lg"
      onClick={(event) => {
        const area = event.currentTarget.getBoundingClientRect();
        onPick(dotsAt(dots, event.clientX - area.left, event.clientY - area.top));
      }}
    >
      {/* role이 없으면 svg가 listbox와 option 사이를 끊어 점이 접근성 트리에서 option이 되지 못한다 */}
      <svg role="none" width={width} height={height} className="block max-w-full">
        <g aria-hidden="true" className="fill-muted-foreground text-xs tabular-nums">
          {ticks.map(({ value, label }) => {
            const y = box.bottom - ((value - lo) / (hi - lo)) * (box.bottom - box.top);
            return (
              <g key={label}>
                <line x1={box.left} x2={box.right} y1={y} y2={y} stroke="var(--border)" strokeDasharray="3 3" />
                <text x={box.left - 14} y={y + 4} textAnchor="end">
                  {label}
                </text>
              </g>
            );
          })}
          {dayTicks(from, to).map((day) => (
            <text key={day} x={xOf(day)} y={height - 8} textAnchor="middle">
              {(page.period === "1y" ? day.slice(2) : day.slice(5)).replaceAll("-", ".")}
            </text>
          ))}
        </g>
        {picked ? <circle cx={picked.x} cy={picked.y} r={17} className="fill-accent stroke-primary" strokeWidth={2} /> : null}
        {(picked ? [...dots.filter((d) => d !== picked), picked] : dots).map(({ id, record, x, y }) => {
          const text = dotText(record, basis);
          return (
            <g key={id} id={`${uid}${id}`} role="option" aria-selected={id === selected} aria-label={text} transform={`translate(${x} ${y})`}>
              <title>{text}</title>
              <MarkPath mark={markFor(record.store_id)} />
            </g>
          );
        })}
      </svg>
    </div>
  );
}
