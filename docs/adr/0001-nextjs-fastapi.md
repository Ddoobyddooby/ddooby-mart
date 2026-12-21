# ADR-0001: Next.js + FastAPI Monorepo

상태: 사용자 채택 (STEP 06) · 2026-12-10

## 맥락
초기 개인 운영과 장기 AI 이미지 처리, 데이터 수집 자동화 및 다중 클라이언트 확장이 필요하다.

## 결정
Next.js + TypeScript 프론트, FastAPI + Python 모듈러 모놀리스 백엔드를 동일 저장소에서 독립 배포한다. OpenAPI 계약 및 동일 출처 프록시, FastAPI 단일 도메인 책임. Supabase PostgreSQL + SQLAlchemy, SQL Migration 일원화.

## 대안
Next.js 풀스택은 초기 비용과 운영이 단순하지만 Python 처리 분리 가능성이 있다. React SPA + FastAPI는 프론트 서버 운영이 단순하지만 SSR/SEO를 별도 고려해야 한다.

## 결과
Python 생태계 활용 및 API 재사용에 유리하나 배포 단위·인증·계약 관리 및 비용 부담 증가. Worker는 실제 처리량/복구 요구에 따라 도입한다. 호스팅·실제 성능은 미검증, claude-main이 검증한다.

## 관련 회고

[T01](../learning/T01-workspace.md) · [T02](../learning/T02-home.md) · [T03](../learning/T03-readiness.md) · [T05](../learning/T05-admin-auth.md) · [T10](../learning/T10-api-contract.md)
