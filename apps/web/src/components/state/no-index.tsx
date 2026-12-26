/**
 * 끝났거나 없는 행사 화면을 검색 결과에서 뺀다. 행사는 브라우저가 조회하므로 서버 HTML에는 없고 조회한 뒤에 붙는다.
 * 서버가 조회하는 상품·마트는 generateMetadata의 robots를 쓴다. 조회에 실패한 화면에는 두지 않는다.
 */
export function NoIndex() {
  return <meta name="robots" content="noindex" />;
}
