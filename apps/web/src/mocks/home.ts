/**
 * 홈 화면 예시(목) 데이터 — T02 전용. 이 파일이 화면 데이터의 유일한 출처다.
 *
 * - 상품·마트·전단지·가격은 모두 가상이다(시안 docs/design/T02-home/ 와 같은 값).
 * - 화면에는 반드시 MOCK_NOTICE("예시 데이터")를 함께 표시한다.
 * - 금액·비율은 API 계약과 같은 "숫자만 담은 문자열"이다. 비교 결과(percent, storeCount)는
 *   서버가 계산해 준다는 전제로 값 자체를 둔다. 웹은 계산하지 않는다.
 * - T10 이후 API 연결 때 이 모듈을 API 호출로 바꾼다.
 */
import type { DecimalStr, Won } from "@/lib/money";

export const MOCK_NOTICE = "예시 데이터";

export type IconKey = "carrot" | "beef" | "milk" | "wheat" | "egg";

export type Region = {
  code: string;
  name: string;
  /** false면 데이터 없음 상태(state-unsupported-region)를 보여준다. */
  supported: boolean;
};

export type Category = { id: string; name: string; icon: IconKey };

export type DealComparison = {
  /** 비교 기준. 예: "일반 판매가 평균" */
  basis: string;
  /** 기준 대비 차이 비율(%). 서버 계산값. */
  percent: DecimalStr;
  direction: "lower" | "higher";
  /** 실제 비교한 마트 수 (BR-014) */
  storeCount: number;
};

export type Deal = {
  id: string;
  name: string;
  spec: string;
  price: Won;
  source: string;
  icon: IconKey;
  comparison?: DealComparison;
};

export type RecentItem = { id: string; name: string; spec: string; icon: IconKey };

export type HomeData = {
  /** 오늘 특가 목록 전체에 적용되는 기준일 (YYYY-MM-DD, KST) */
  dealsAsOf: string;
  deals: Deal[];
  recent: RecentItem[];
};

export const DEFAULT_REGION_CODE = "jigeum";
export const UNSUPPORTED_REGION_CODE = "unsupported-example";

const REGIONS: readonly Region[] = [
  { code: DEFAULT_REGION_CODE, name: "다산동 지금지구", supported: true },
  { code: UNSUPPORTED_REGION_CODE, name: "예시 미지원 지역", supported: false },
];

/** 알 수 없는 코드나 빈 값은 기본 지역(지금지구)으로 본다. */
export function getMockRegion(code?: string | null): Region {
  return REGIONS.find((r) => r.code === code) ?? (REGIONS[0] as Region);
}

export const MOCK_CATEGORIES: readonly Category[] = [
  { id: "vegetables", name: "채소", icon: "carrot" },
  { id: "meat", name: "정육", icon: "beef" },
  { id: "eggs-dairy", name: "계란·유제품", icon: "milk" },
  { id: "rice-grains", name: "쌀·잡곡", icon: "wheat" },
];

const MOCK_HOME: HomeData = {
  dealsAsOf: "2026-12-10",
  deals: [
    {
      id: "mock-egg-10",
      name: "신선 특란",
      spec: "국산 · 10개입",
      price: "3990",
      source: "지금마루마트 전단지",
      icon: "egg",
      comparison: { basis: "일반 판매가 평균", percent: "20", direction: "lower", storeCount: 3 },
    },
    {
      id: "mock-onion-1kg",
      name: "햇양파",
      spec: "국산 · 1kg",
      price: "2490",
      source: "다산한들마트 전단지",
      icon: "carrot",
    },
    {
      id: "mock-milk-900",
      name: "흰우유",
      spec: "900mL",
      price: "1990",
      source: "도란식자재마트 전단지",
      icon: "milk",
    },
  ],
  recent: [
    { id: "mock-recent-onion", name: "양파", spec: "1kg", icon: "carrot" },
    { id: "mock-recent-rice", name: "백미", spec: "10kg", icon: "wheat" },
  ],
};

/** 지원 지역이면 홈 데이터, 미지원 지역이면 null(데이터 없음). */
export function getMockHome(region: Region): HomeData | null {
  return region.supported ? MOCK_HOME : null;
}
