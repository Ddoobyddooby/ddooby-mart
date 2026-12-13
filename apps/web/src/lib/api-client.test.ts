// T10: 생성 계약 타입(@ddooby-mart/api-client)을 web의 typecheck 환경(tsc --noEmit)에서 import할 수
// 있는지 확인한다. 웹 코드가 실제로 생성 타입을 쓰는 일은 공개 API(T23)부터다.
import type { components, paths, Schema } from "@ddooby-mart/api-client";
import { describe, expectTypeOf, it } from "vitest";

describe("@ddooby-mart/api-client 타입", () => {
  it("오류 응답·경로 타입을 web에서 쓸 수 있다", () => {
    type ErrorBody = Schema<"ErrorBody">;
    expectTypeOf<ErrorBody["code"]>().toEqualTypeOf<string>();
    expectTypeOf<components["schemas"]["ErrorResponse"]["error"]>().toEqualTypeOf<ErrorBody>();
    expectTypeOf<paths>().toHaveProperty("/api/v1/regions");

    // 타입이 any로 풀리면 아래 대입이 통과해 @ts-expect-error가 typecheck를 실패시킨다.
    // @ts-expect-error code는 필수 문자열이다
    const broken: ErrorBody = { message: "x" };
    void broken;
  });
});
