import { ShoppingBasket } from "lucide-react";

/** 품목 그림. B안 원본(assets/T21-home-src/index.html)과 같은 방식으로 직접 그린 SVG. 관리자가 새로 만든 카테고리는 장바구니 아이콘으로 대신한다. */
const ART: Record<string, React.ReactNode> = {
  // 특정 상품이 아니라 카테고리를 뜻하므로 채소·과일은 여러 가지를 함께 그린다
  vegetables: (
    <>
      <path fill="#319061" d="M20 20Q5 17 9 8Q12 5 15 7Q17 1 22 4Q28 1 29 7Q35 7 33 13Q31 20 20 20Z" />
      <path stroke="#8fd0a6" strokeWidth="1.8" strokeLinecap="round" d="M21 19V8m0 7-5-4m5 2 5-4" />
      <path fill="#ff8637" d="M3 37Q5 19 15 18Q22 21 18 27Q13 34 3 37Z" />
      <path stroke="#ca4e22" strokeWidth="1.8" strokeLinecap="round" d="m10 24 4 3m-7 2 3 2" />
      <path fill="#eba23a" d="M29 16Q30 20 34 22Q39 25 37 31Q35 37 28 37Q21 37 19 31Q18 25 24 22Q28 20 29 16Z" />
      <path stroke="#b86e1c" strokeWidth="1.5" strokeLinecap="round" d="M28 22Q23 28 26 34m3-12Q34 28 31 34" />
    </>
  ),
  fruits: (
    <>
      <path fill="#e2483f" d="M16 12Q6 7 3 17Q1 29 10 34Q14 36 16 34Q19 36 23 33Q31 27 28 16Q25 8 16 12Z" />
      <path stroke="#8a4a24" strokeWidth="2.2" strokeLinecap="round" d="M16 13Q15 8 17 5" />
      <path fill="#319061" d="M18 8Q21 1 28 4Q25 11 18 8Z" />
      <path stroke="#ffb0a6" strokeWidth="2" strokeLinecap="round" d="M7 20Q7 16 10 15" />
      <circle cx="29" cy="28" r="9" fill="#ff9c2e" />
      <path fill="#319061" d="M29 20Q32 16 36 18Q34 22 29 20Z" />
      <path stroke="#ffd59a" strokeWidth="1.8" strokeLinecap="round" d="M24 28Q24 25 27 24" />
    </>
  ),
  ramen: (
    <>
      <path stroke="#a9693a" strokeWidth="2.2" strokeLinecap="round" d="M22 17 34 2m-7 15L38 5" />
      <path fill="#ffd564" d="M5 21Q5 12 13 13Q18 8 24 12Q34 11 35 21Z" />
      <path stroke="#e39a26" strokeWidth="1.8" strokeLinecap="round" d="M9 20Q9 16 13 16m1 4Q14 15 19 15m1 5Q20 16 25 16" />
      <circle cx="29" cy="18" r="4.5" fill="#fffdf7" />
      <circle cx="29" cy="18" r="2.2" fill="#ffb11b" />
      <path fill="#d8463c" d="M2 21H38Q37 32 28 35V37H12V35Q3 32 2 21Z" />
      <path stroke="#ffc9bd" strokeWidth="2" d="M5 26H35" />
    </>
  ),
  beverages: (
    <>
      <path fill="#4096da" d="M6 9h11l2 4v21q0 3-3 3H7q-3 0-3-3V13Z" />
      <path fill="#cfe6f7" d="M7 5h9v4H7Z" />
      <path fill="#fbfeff" d="M4 18h15v10H4Z" />
      <circle cx="11.5" cy="23" r="3" fill="#ff9c2e" />
      <path stroke="#d8463c" strokeWidth="2.2" strokeLinecap="round" d="M29 18 31 7l5-2" />
      <path fill="#eaf5fc" stroke="#5e92b6" d="M20 15H38L36 37H22Z" />
      <path fill="#ffb03a" d="M21.2 20H36.8L35.4 36H22.6Z" />
      <path fill="#fff3da" d="M25 24h4v4h-4zm4 5h4v4h-4z" />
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
const TILE: Record<string, string> = { vegetables: "bg-[#fff0e8]", milk: "bg-[#eaf4fe]", beverages: "bg-[#eaf4fe]" };

/** 장식용 카테고리 그림. 뜻은 옆의 텍스트가 전하므로 스크린리더에서 숨긴다. */
export function CategoryArt({ code, className }: { code: string; className?: string }) {
  const art = Object.hasOwn(ART, code) ? ART[code] : undefined;
  if (art) {
    return (
      <svg aria-hidden="true" viewBox="0 0 40 40" fill="none" className={className}>
        {art}
      </svg>
    );
  }
  return (
    <span aria-hidden="true" className={`grid place-items-center text-primary ${className ?? ""}`}>
      <ShoppingBasket className="size-3/4" strokeWidth={1.75} />
    </span>
  );
}

export function tileColor(code: string): string {
  return (Object.hasOwn(TILE, code) && TILE[code]) || "bg-[#fff3df]";
}
