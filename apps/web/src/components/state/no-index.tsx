/**
 * 없는 상품·마트·행사 화면을 검색 결과에서 뺀다. loading.tsx 때문에 조회 전에 200이 나가 404로 답할 수 없다.
 * 상품·마트는 서버가 보내는 HTML에 있고, 행사는 브라우저가 조회한 뒤에 붙는다(서버 HTML에는 없다).
 * 조회에 실패한 화면에는 두지 않는다(있는 화면이 색인에서 빠진다).
 */
export function NoIndex() {
  return <meta name="robots" content="noindex" />;
}
