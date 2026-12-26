import type { MetadataRoute } from "next";

/** 아이콘을 바꿀 때는 public/icons의 파일만 같은 이름으로 바꾼다. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "동네 장보기 가격 비교",
    short_name: "동네 장보기",
    description: "동네마트 가격과 할인 정보를 비교해 합리적인 장보기를 돕습니다.",
    lang: "ko",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#ffffff",
    theme_color: "#e4efea",
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
