통과 (nit 1건)

# 짧은 독립 리뷰 — 속도 테스트 통계 (PR #63)

- 리뷰어: claude-review. 대상: origin/fix/speed-test-stats `00f4004`, 기준 origin/main `4c9b0c1`
- 방식: 자기 detached worktree와 격리 Supabase 스택(project `ddooby-mart-rv-a1b2c3d4`, 포트 27340~27349). 공유 DB 54322와 금지 포트는 쓰지 않았다. 코드 수정·커밋 없음

## 판정: 반영 가능 (반영 보류 없음)

## 볼 것별 결과

1. **단언·시간 상한**: 약해지지 않았다. 결과 단언(기록 500건·truncated·on_chart·latest_before, 상세 합계 500·마트 목록 100), 쿼리 수 단언(history·detail 안의 `counted.calls == 2`), `check_speed(2000, …)` 모두 그대로다. 측정 전 실제 데이터로 ANALYZE하므로 CI의 "통계 없는 빈 테이블" 우연 대신 운영과 비슷한 조건을 잰다
2. **소유자 연결(mdb)로 놓치는 것**: 성능에서는 사실상 없다. 다섯 테이블의 `app_api` 정책이 모두 `using (true)`라 RLS 비용이 거의 0이다(`supabase/migrations` 729~738행). 권한·RLS 동작은 이 두 테스트가 아니라 같은 파일의 adb 테스트와 HTTP 테스트가 검증하므로 기능 검증 공백도 없다. `test_store_prices.py`의 `test_thousand_products_speed`와 같은 방식이라 일관된다
3. **clean_stats 삭제 영향**: 다른 사용처가 없다(저장소 전체 grep 0건). `time` import 삭제도 conftest의 다른 코드에 영향이 없다
4. **CI에서 price_records가 남는 원인**: 코드에서는 연결 누수가 보이지 않는다. 앱은 풀 없이 요청마다 연결을 열고 닫는다(`app/db/connection.py`). 테스트에서 직접 연 연결(test_concurrency·test_t08_rules·test_price_history)은 모두 finally에서 닫는다. session·module fixture도 연결을 쥐고 있지 않는다. `reltuples=0, relpages>0`은 VACUUM이 끝부분 truncate를 건너뛴 상태다. 같은 시점의 autovacuum·autoanalyze가 잠금이나 스냅숏(xmin)을 잡고 있었을 가능성이 커 보인다(추정, 확인 안 함). 제품 결함으로 볼 근거는 없다

## 참고 (반영 보류 아님)

- nit: 두 테스트의 ANALYZE 목록에 `app.stores`가 없다. history 테스트는 마트 20곳을 넣고 쿼리가 stores를 조인한다(`product/repository.py:315`). 예전 clean_stats는 stores도 검사했고, `test_thousand_products_speed`도 stores를 ANALYZE한다. stores는 행이 적어 잘못 추정해도 위험은 낮다. 맞추려면 목록에 `app.stores`(행사 쪽은 `app.regions`도)를 넣으면 된다
- 참고: 트랜잭션 안의 ANALYZE는 pg_statistic만 롤백되고, pg_class의 reltuples·relpages는 그 자리에서 바뀐 값이 롤백 뒤에도 남는다. 뒤 테스트에서는 행 수를 많게 추정하는 쪽이라 위험이 적고, 기존 test_store_prices와 같다

## API 전체 pytest (CI api-db 조건)

- 조건: CI api-db 잡과 같다. 격리 스택을 `supabase start -x realtime,imgproxy,mailpit,postgres-meta,studio,edge-runtime,logflare,vector,supavisor`로 띄우고 `TEST_DATABASE_URL`·`TEST_SUPABASE_URL`·`TEST_SUPABASE_PUBLISHABLE_KEY`·`TEST_SUPABASE_SECRET_KEY` 4개와 `CI=true`, `CI_FORBID_SKIPS=1`을 넣고 `uv --directory apps/api run --locked pytest`를 실행했다. 로컬 macOS(Docker)이며 GitHub 실행기는 아니다
- 결과: **3188 passed, 0 skipped, 0 failed**, 경고 20건(pydantic 직렬화 경고, main CI와 같다), 422.58초. 종료 코드 0
- 속도 테스트(-s 재실행, CI=true): history_3m 50.2ms·1y 29.1ms, promotion_detail 49.0ms·store_filter 25.0ms, store_prices 149.9ms, price_check_full 180.5ms. 모두 상한 2000ms보다 훨씬 낮다
- 실행 뒤 격리 스택은 `supabase stop --no-backup`으로 내렸고, 실행 때문에 바꾼 worktree의 `supabase/config.jsonc`는 원래대로 되돌렸다
