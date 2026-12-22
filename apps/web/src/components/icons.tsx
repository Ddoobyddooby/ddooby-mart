import { Apple, CupSoda, ShoppingBasket, Soup, type LucideIcon } from "lucide-react";

/** 품목 그림. 원본: assets/T21-home-src/index.html(직접 그린 SVG). 없는 카테고리는 lucide 아이콘으로 대신한다. */
const ART: Record<string, React.ReactNode> = {
  vegetables: (
    <>
      <path fill="#319061" d="M22 17Q12 1 22 3L26 11Q31 -3 34 5L30 12Q44 9 36 17L26 20Z" />
      <path fill="#ff8637" d="M3 36Q13 3 25 15T3 36" />
      <path stroke="#ca4e22" strokeWidth="2" d="M13 17l5 4m-8 3 4 3" />
    </>
  ),
  meat: (
    <>
      <path fill="#b93438" d="M4 23L21 7Q37 4 38 21Q37 34 12 36Q3 36 4 23" />
      <path fill="#ff8276" stroke="#fbdac0" strokeWidth="2" d="M5 21Q16 1 30 6Q45 18 26 26Q0 38 5 21Z" />
      <circle cx="25" cy="15" r="5" fill="#fff3da" />
      <path d="M10 26L18 16" stroke="white" strokeWidth="2" />
    </>
  ),
  milk: (
    <>
      <path fill="#fbfeff" stroke="#5e92b6" d="M13 4h15v5l5 7v20H8V16l5-7Z" />
      <path fill="#4096da" d="M13 3h15v5H13ZM8 19h25v14H8Z" />
      <path fill="#1269ad" d="M25 16l3-7 5 7v20h-8Z" />
      <path fill="white" d="M16 21q-8 9 0 10 8-1 0-10" />
    </>
  ),
  rice: (
    <>
      <path fill="#e1ab5d" d="M12 3h16l-3 7Q40 35 29 37H10Q0 34 15 10Z" />
      <path stroke="#8a5120" strokeWidth="3" d="M12 10h16" />
      <ellipse cx="20" cy="25" rx="10" ry="8" fill="#fff7de" />
      <path stroke="#569541" strokeWidth="2" d="M20 30V19m0 6-5-4m5 6 5-5" />
    </>
  ),
  eggs: (
    <>
      <path fill="#d99550" d="M4 24C3 11 16 -2 23 12S7 39 4 24" />
      <path fill="#fffdf7" stroke="#deb98a" d="M16 25C16 14 27 4 33 13S41 33 29 36Q16 37 16 25" />
      <circle cx="27" cy="26" r="7" fill="#ffb11b" />
    </>
  ),
};
const FALLBACK: Record<string, LucideIcon> = { fruits: Apple, ramen: Soup, beverages: CupSoda };
const TILE: Record<string, string> = { vegetables: "bg-[#fff0e8]", milk: "bg-[#eaf4fe]", beverages: "bg-[#eaf4fe]" };

/** 장식용 카테고리 그림. 뜻은 옆의 텍스트가 전하므로 스크린리더에서 숨긴다. */
export function CategoryArt({ code, className }: { code: string; className?: string }) {
  const art = ART[code];
  if (art) {
    return (
      <svg aria-hidden="true" viewBox="0 0 40 40" fill="none" className={className}>
        {art}
      </svg>
    );
  }
  const Icon = FALLBACK[code] ?? ShoppingBasket;
  return (
    <span aria-hidden="true" className={`grid place-items-center text-primary ${className ?? ""}`}>
      <Icon className="size-3/4" strokeWidth={1.75} />
    </span>
  );
}

export function tileColor(code: string): string {
  return TILE[code] ?? "bg-[#fff3df]";
}
