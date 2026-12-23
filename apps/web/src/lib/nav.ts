/** 하단 탭 선택 여부. 상품 상세는 가격비교에 속한다. 홈(/)은 정확히 일치할 때만, 나머지는 하위 경로까지 선택으로 본다. */
export function isTabActive(href: string, pathname: string): boolean {
  if (href === "/") return pathname === "/";
  if (href === "/search" && pathname.startsWith("/products/")) return true;
  return pathname === href || pathname.startsWith(`${href}/`);
}
