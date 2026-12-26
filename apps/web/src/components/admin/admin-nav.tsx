import Link from "next/link";

import { cn } from "@/lib/utils";

export type AdminSection = "home" | "regions" | "stores" | "categories" | "product-groups" | "products" | "prices" | "promotions" | "price-sources" | "collections" | "operations" | "security";

export const ADMIN_MENU: { section: Exclude<AdminSection, "home">; href: string; label: string; description: string }[] = [
  { section: "regions", href: "/admin/regions", label: "지역", description: "동네(지역) 등록·이름 수정·비활성화" },
  { section: "stores", href: "/admin/stores", label: "마트", description: "지역별 마트 등록·주소 수정·비활성화" },
  { section: "categories", href: "/admin/categories", label: "카테고리", description: "상품 분류와 단위가격 기준량 관리" },
  { section: "product-groups", href: "/admin/product-groups", label: "상품군", description: "카테고리 안의 상품 묶음(예: 라면, 계란) 관리" },
  { section: "products", href: "/admin/products", label: "상품", description: "상품 등록·바코드·별칭·마트별 상품 관리" },
  { section: "prices", href: "/admin/prices", label: "가격", description: "마트별 가격 입력·정정·철회와 정정 이력" },
  { section: "promotions", href: "/admin/promotions", label: "행사", description: "전단지·매장 행사 등록, 기간 모름 행사의 기간 확정" },
  { section: "price-sources", href: "/admin/price-sources", label: "출처", description: "가격 근거(전단지·영수증·가격표·직접 확인) 목록" },
  { section: "collections", href: "/admin/collections", label: "수집", description: "전단지·영수증·가격표 사진 올리기와 올린 수집 확인" },
  { section: "operations", href: "/admin/operations", label: "운영", description: "AI 비용·추출 기록·공공데이터 수집 상태 확인" },
  { section: "security", href: "/admin/security", label: "보안", description: "로그인에 쓰는 인증 앱 확인, 예비 앱 추가·삭제" },
];

/** 관리자 공통 탐색. 현재 위치는 aria-current와 밑줄로 표시(색만으로 구분하지 않음). */
export function AdminNav({ current }: { current: AdminSection }) {
  const links = [{ section: "home" as const, href: "/admin", label: "홈" }, ...ADMIN_MENU];
  return (
    <nav aria-label="관리 메뉴" className="border-b bg-surface">
      <ul className="mx-auto flex w-full max-w-5xl gap-1 overflow-x-auto px-2 sm:px-4">
        {links.map((link) => {
          const selected = link.section === current;
          return (
            <li key={link.section}>
              <Link
                href={link.href}
                aria-current={selected ? "page" : undefined}
                className={cn(
                  "flex h-11 items-center border-b-2 px-3 text-sm whitespace-nowrap",
                  selected ? "border-primary font-bold text-primary" : "border-transparent text-muted-foreground hover:text-foreground",
                )}
              >
                {link.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
