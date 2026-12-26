/**
 * 없는 상품·마트·행사 화면을 검색 결과에서 뺀다. React가 <head>로 옮긴다.
 * 없는 상품·마트는 proxy.ts가 404로도 답한다. 다른 지역의 마트와 끝난 행사는 200이라 이 표시만 있다.
 * 조회에 실패한 화면에는 두지 않는다(있는 화면이 색인에서 빠진다).
 */
export function NoIndex() {
  return <meta name="robots" content="noindex" />;
}
