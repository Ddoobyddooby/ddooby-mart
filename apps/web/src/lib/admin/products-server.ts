/** 서버 전용(next/headers 쿠키 사용). 상품(T07) 관리자 API 조회. 클라이언트 컴포넌트에서 가져오지 않는다. */
import { PAGE_LIMIT, activeQuery, isUuid, type ActiveFilter, type Page } from "@/lib/admin/catalog";
import { adminApi } from "@/lib/admin/catalog-server";
import { parseItemsPage, parseProduct, parseProductDetail, parseStoreProduct, type Product, type ProductDetail, type StoreProduct } from "@/lib/admin/products";

export type Fetched<T> = { ok: true; value: T } | { ok: false; status: number | null };

export type ProductListOptions = {
  filter: ActiveFilter;
  categoryId?: string;
  groupId?: string;
  q?: string;
  cursor?: string;
  limit?: number;
};

export async function listProducts(options: ProductListOptions): Promise<Fetched<Page<Product>>> {
  const result = await adminApi({
    method: "GET",
    path: "/api/v1/admin/products",
    query: {
      active: activeQuery(options.filter),
      category_id: options.categoryId,
      group_id: options.groupId,
      q: options.q,
      limit: String(options.limit ?? PAGE_LIMIT),
      cursor: options.cursor,
    },
  });
  if (!result.ok) return { ok: false, status: result.status };
  const page = parseItemsPage(result.data, parseProduct);
  return page ? { ok: true, value: page } : { ok: false, status: null };
}

export async function getProduct(id: string): Promise<Fetched<ProductDetail>> {
  if (!isUuid(id)) return { ok: false, status: 404 };
  const result = await adminApi({ method: "GET", path: `/api/v1/admin/products/${id}` });
  if (!result.ok) return { ok: false, status: result.status };
  const detail = parseProductDetail(result.data);
  return detail ? { ok: true, value: detail } : { ok: false, status: null };
}

export async function listStoreProducts(options: { productId: string; cursor?: string; limit?: number }): Promise<Fetched<Page<StoreProduct>>> {
  const result = await adminApi({
    method: "GET",
    path: "/api/v1/admin/store-products",
    query: { product_id: options.productId, limit: String(options.limit ?? PAGE_LIMIT), cursor: options.cursor },
  });
  if (!result.ok) return { ok: false, status: result.status };
  const page = parseItemsPage(result.data, parseStoreProduct);
  return page ? { ok: true, value: page } : { ok: false, status: null };
}
