import { ScanBarcode, Search } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { NameSearchLink } from "@/features/search/name-search-link";
import { scanHref } from "@/lib/consumer/price-check-place";

/** 가격 체크 첫 화면(시안 A). */
export function StartScreen({ regionCode }: { regionCode: string }) {
  return (
    <div className="mx-auto w-full max-w-[520px] px-5 pt-7 text-center">
      <h1 className="text-left text-[23px] font-extrabold">가격 체크</h1>
      <Hero />
      <h2 className="text-[22px] font-extrabold">매장에서 본 가격이 궁금할 때</h2>
      <p className="mt-2 mb-7 text-base text-muted-foreground">
        상품을 찍고 가격을 입력하면
        <br />
        동네 마트의 일반가와 비교할 수 있어요.
      </p>
      <Button asChild className="h-13 w-full text-[17px]">
        <Link href={scanHref(regionCode)}>
          <ScanBarcode aria-hidden="true" className="size-5" />
          바코드 스캔
        </Link>
      </Button>
      <Button asChild variant="outline" className="mt-2.5 h-13 w-full border-[#a5beb3] text-[17px] text-primary">
        <NameSearchLink regionCode={regionCode}>
          <Search aria-hidden="true" className="size-5" />
          상품 이름으로 찾기
        </NameSearchLink>
      </Button>
    </div>
  );
}

const BARS = [0, 5, 8, 14, 18, 25, 28, 34, 39, 44, 49];
const BAR_WIDTHS = [3, 1, 4, 2];

/** 시안 원본(.codex-out/T25-design)의 자체 그림. 장식이라 스크린리더에서 숨긴다. */
function Hero() {
  return (
    <svg aria-hidden="true" viewBox="0 0 260 170" fill="none" className="mx-auto mt-8 mb-5 h-auto w-[248px] max-w-full">
      <ellipse cx="130" cy="88" rx="112" ry="76" fill="#e2f5eb" />
      <g transform="translate(16 60) rotate(-14 40 40) scale(2.1)">
        <path fill="#fbfeff" stroke="#5e92b6" d="M13 4h15v5l5 7v20H8V16l5-7Z" />
        <path fill="#4096da" d="M13 3h15v5H13ZM8 19h25v14H8Z" />
        <path fill="#1269ad" d="M25 16l3-7 5 7v20h-8Z" />
        <path fill="white" d="M16 21q-8 9 0 10 8-1 0-10" />
      </g>
      <g transform="translate(164 70) rotate(16 40 40) scale(2)">
        <path fill="#319061" d="M22 17Q12 1 22 3L26 11Q31 -3 34 5L30 12Q44 9 36 17L26 20Z" />
        <path fill="#ff8637" d="M3 36Q13 3 25 15T3 36" />
        <path stroke="#ca4e22" strokeWidth="2" d="M13 17l5 4m-8 3 4 3" />
      </g>
      <rect x="81" y="21" width="98" height="136" rx="18" fill="#123f35" />
      <rect x="86" y="26" width="88" height="125" rx="14" fill="white" />
      <path d="M120 32h20M119 144h22" stroke="#123f35" strokeWidth="4" strokeLinecap="round" />
      <path d="M97 68V56h12m42 0h12v12m0 35v12h-12m-42 0H97v-12" stroke="#008662" strokeWidth="3" />
      {BARS.map((x, i) => (
        <rect key={x} x={104 + x} y="68" width={BAR_WIDTHS[i % 4]} height="35" fill="#17382f" />
      ))}
      <path d="M92 85h76" stroke="#ff8058" strokeWidth="3" />
      <path d="M197 26l3 10 10 3-10 3-3 10-3-10-10-3 10-3Z" fill="#ffb341" />
    </svg>
  );
}
