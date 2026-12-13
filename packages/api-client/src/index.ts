// ddooby-mart API 계약 타입. src/schema.ts는 생성물이다 — 직접 고치지 말고 루트에서
// `pnpm api:generate`를 실행한다(FastAPI → openapi.json → schema.ts).
export type { components, operations, paths } from "./schema";

import type { components } from "./schema";

/** OpenAPI components.schemas의 이름별 타입. 예: `Schema<"ErrorResponse">` */
export type Schema<Name extends keyof components["schemas"]> = components["schemas"][Name];
