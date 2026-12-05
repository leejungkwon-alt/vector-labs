# C:\SAJU 미커밋 변경 분류 (Triage)

- 작성일: 2026-11-22
- 대상 워크트리: `C:\SAJU` (branch `feat/mbti-contrast`, HEAD `9ec9a8d`)
- 작성 위치: `C:\SAJU-mbti-merge` (문서만 추가, `C:\SAJU`는 **읽기 전용**으로만 조회)
- 검사 방식: `git status --short`, `git diff`(+`--cached`), `git log --all -S`, 해시 비교 — **코드 수정/git 쓰기/배포/DB 접속 없음**

> 요약: 미커밋 변경은 **스테이징 1건(빈 `eas.json`)**, **미스테이징 수정 8건**, **삭제 스테이징 26건(레거시 fix 스크립트)**, **미추적 12건**입니다.
> 결제·인증 (A) 변경에는 **어떤 브랜치/커밋에도 존재한 적 없는 로컬 전용 코드**(`refreshUser`/`applyWalletSnapshot`)가 포함되어 있어 **유실 시 복구 불가** — 최우선 커밋 대상입니다.

---

## 1. 파일별 분류

### (A) 결제·인증 동작에 필요한 변경

| 파일 | 상태 | stat |
|---|---|---|
| `frontend/src/store/authStore.ts` | `M` (미스테이징) | 56줄 추가 |
| `frontend/src/api/client.ts` | `M` (미스테이징) | +8 / −1 |
| `frontend/app/(tabs)/home.tsx` | `M` (미스테이징) | +34 / −13 (CRLF→LF 경고) |
| `frontend/src/components/SocialLoginModal.tsx` | `M` (미스테이징) | +5 / −1 |

### (B) 앱 설정

| 파일 | 상태 | 비고 |
|---|---|---|
| `frontend/app.json` | `M` (미스테이징) | +50줄, iOS `privacyManifests` 블록 |
| `eas.json` (루트) | **`A` (스테이징, 빈 blob `e69de29`)** | 워킹트리에 21줄 내용. HEAD에는 **없음** |
| `frontend/package-lock.json` | `M` (미스테이징) | +7,842 / −4,293 (jest 계열 lock 재생성, §5-2) |
| `package.json` (루트) | `??` (미추적) | 55 bytes, `{"dependencies":{"typescript":"^7.0.2"}}` |
| `package-lock.json` (루트) | `??` (미추적) | 12,011 bytes |
| `app.json` (루트) | `??` (미추적) | 2,157 bytes, `expo.extra.eas.projectId` 포함 |

### (C) 정리성 변경

| 항목 | 상태 |
|---|---|
| `scripts/*.py` 25개 삭제 | `D` (스테이징됨) — `02_tma_ux`, `03_safe_telegram_share`, … `31_remove_iap_plugin`, `fix_provider_ui_context` |
| `scripts/famous_reports/IU_(이지은).json` | `D` (스테이징됨, 117줄) |
| `scripts/famous_reports/IU_이지은.json` | `??` (미추적, 2,991 bytes) — 위 파일의 **파일명 정규화(NFC/NFD) 대체본** |
| `scripts/add-purchase-i18n.mjs` | `M` (미스테이징) — 키 단위 멱등 처리 + `subscriptionManageTelegram` 5개 언어 추가 |
| `scripts/add_locale_keys.py`(4,044B), `scripts/analyze_famous_reports.py`(2,328B), `scripts/validate_famous.py`(6,505B) | `??` (미추적) |
| `docs/GYEOL_AUDIT.md`, `docs/MBTI_PLAN.md`(33,617B) | `??` (미추적 문서) |
| `weekly_ready_to_publish/publish_1주차_20261117.md`, `publish_2주차_20261117.md` | `??` (미추적, 4,029 / 5,578 bytes) |

### (D) 기타

| 파일 | 상태 | 비고 |
|---|---|---|
| `frontend/src/components/poem/PoemFlipCard.tsx` | `M` (미스테이징) | +85 / −46 — 네이티브 배경화면 미리보기/저장(Modal + view-shot + Sharing) |
| `frontend/src/components/poem/PoemWallpaperShot.tsx` | `??` (미추적, 4,856 bytes) | 위 변경이 `require`하는 **필수 신규 컴포넌트** |
| `content_generator.py` (루트) | `??` (미추적, 11,136 bytes) | 루트 잡파일 의심 |

**지시서와의 차이 (확인 필요)**
- `frontend/src/components/PaymentModal.tsx`는 `C:\SAJU`에서 **변경 없음**(`git status`/`git diff` 모두 공백) → (A)에 넣을 미커밋 변경이 없습니다.
- 실제 타입 오류 3건은 `PaymentModal.tsx`에서 발생하지만, 원인 제공자는 **미커밋인 `authStore.ts`·`client.ts`(§2)** 이고 `PaymentModal.tsx` 자체는 커밋된 그대로입니다.

---

## 2. (A) 결제·인증 변경 상세 (diff 요약)

### 2-1. `frontend/src/store/authStore.ts` — 56줄 추가 (삭제 0, 순수 추가)

**무엇을 하는가** — 두 개의 새 export:

1. `refreshUser(retries = 2): Promise<User | null>`
   - `api.me()`만 호출해 **유저 정보만** 갱신 (`useAuthStore.setState({ user: me.user })`).
   - 401 → **게스트 토큰 재발급 없이** `null` 반환(결제 직후 `bootstrap()`이 새 익명 계정을 발급해 방금 지급된 크레딧이 사라지는 사고 방지).
   - 그 외 오류 → `800ms × (attempt+1)` 백오프, 최대 2회 재시도. 최종 실패 시 **기존 로그인/유저 상태 유지**.
2. `applyWalletSnapshot(wallet)` — `onetime_credits`(number일 때), `is_premium===true → tier="premium"`, `tier` 순으로 로컬 user 즉시 반영. 결제 직후 화면이 바로 풀리도록 함.

**운영/원격 반영 여부: 미반영 (유실 위험 최상)**

| 검사 | 결과 |
|---|---|
| `git log --all -S 'applyWalletSnapshot' -- frontend/src/store/authStore.ts` | **0건** |
| `git log --all -S 'export const refreshUser'` | **0건** |
| `feat/mbti-contrast-merged`의 `authStore.ts` (직전 task) | **56줄 전부 부재** |

→ 이 코드는 **로컬 워킹트리에만** 존재. 디스크 손실·`git checkout/restore` 시 영구 소실.

**개인정보·키 하드코딩**: 없음. 추가 56줄에 문자열 상수·URL·키·토큰 없음(`console.warn` 로깅만). `any` 사용 2곳은 타입 안전성 개선 여지(동작 영향 없음).

### 2-2. `frontend/src/api/client.ts` — +8 / −1

`verifyGooglePurchase` 응답 타입을 `{ status; kind }` → `{ status; kind; granted?; tier?; is_premium?; onetime_credits? }`로 **타입만 확장**(런타임 로직 무변경, 45s 타임아웃 유지).
→ 이 확장이 없으면 `PaymentModal.tsx(125,11) TS2559`가 발생합니다. 즉 **현재 타입 오류의 직접 해결책**입니다.
**이력**: 어떤 커밋에도 없음(`-S` 0건). **키 하드코딩**: 없음(기존 `request` 헬퍼 그대로).

### 2-3. `frontend/app/(tabs)/home.tsx` — +34 / −13

- `queryKey`에 `creditUsed` 추가 → 1회권 사용 후 **같은 리포트 재요청(=재차감) 방지**.
- `data` 로드 후 `useAuthStore.getState().bootstrap()` → **`refreshUser()`** 로 교체 ← (A)의 핵심.
- `useFocusEffect`: 화면 복귀 시 `refreshUser()` → `tier`/`onetime_credits` 변화 감지 시 `invalidateQueries(["report"])` → 결제 후 stale 콘텐츠 갱신.
- `meta.credit_used === true`를 `showingCreditRef`로 1회만 반영.
**이력**: `credit_used` 서버 경로는 조상 커밋 `75fe6d3`. `refreshUser`/`invalidateQueries` 조합은 **커밋 0건**.
**주의**: 1회권 크레딧 UX와 결제 후 갱신이 혼재 → **(A) 중 병합 충돌 가능성 최고** (§5-4). **키 하드코딩**: 없음.

### 2-4. `frontend/src/components/SocialLoginModal.tsx` — +5 / −1

`const ENABLE_KAKAO_LOGIN = false;` 플래그로 **카카오 버튼만 숨김**(`ENABLE_KAKAO_LOGIN && !isTelegram`). 서버 카카오 검증·`authStore` 카카오 처리는 그대로(주석 명시: 다시 켜려면 `true`만).
**이력**: 커밋 0건. **키 하드코딩**: 없음.

### 2-5. (A) 블록 종합 판정

- 위 4개 파일의 신규 심볼/타입/플래그는 **`git log --all -S` 결과 전부 0건 → 어떤 브랜치에도 없음**.
- 따라서 **"운영 앱에 이미 반영된 코드"가 아니라, 운영에 아직 없는 로컬 미커밋 작업**입니다.
- 게다가 현 `feat/mbti-contrast`/`-merged` HEAD는 `PaymentModal.tsx`가 이 심볼들을 import하므로 **(A)는 "선택적 개선"이 아니라 "없으면 타입체크·결제 갱신이 깨지는 필수 조각"** 입니다.

**민감정보 점검 (마스킹 후 결과)**

| 파일:라인 | 원문 요지 | 판정 |
|---|---|---|
| `authStore.ts:158` | `const clientSecret = process.env.EXPO_PUBLIC_KAKAO_CLIENT_SECRET;` | **환경변수 참조만** → 안전 |
| `authStore.ts:182` | `extraParams: clientSecret ? { client_secret: clientSecret } : {}` | 값 리터럴 없음 → 안전 |
| `authStore.ts:126,246~295` | `Token = ...` (변수 대입) | 변수명 매치, 리터럴 없음 → 안전 |
| `client.ts:34,42` | `token` 변수 / `Authorization: Bearer ${...}` | 기존 코드, 리터럴 없음 → 안전 |
| `scripts/validate_famous.py:90,95` | `token = r.json()["access_token"]` → `Bearer <MASKED>` | 하드코딩 없음(런타임 발급). 단 실서버 호출 스크립트 → §5-1 |

→ (A) 범위에 **비밀값 하드코딩 없음**.

---

## 3. `eas.json` 비교 (인덱스 빈 blob vs 워킹트리 21줄)

**인덱스 상태**
```
$ git ls-files -s -- eas.json
100644 e69de29bb2d1d6434b8b29ae775ad8c2e48c5391 0	eas.json      ← 0바이트(빈 파일)로 스테이징
$ git show HEAD:eas.json
fatal: path 'eas.json' exists on disk, but not in 'HEAD'              ← 이력에 없는 신규 파일
```
→ 누군가 **내용 생성 전에 `git add eas.json`을 실행**해 빈 blob이 스테이징된 상태입니다. 이대로 커밋되면 `eas build`가 빈 설정을 읽습니다.

**워킹트리 내용 (21줄, 비밀값 없음)**
```jsonc
{
  "cli":    { "version": ">= 27.7.2", "appVersionSource": "remote" },
  "build":  {
    "development": { "developmentClient": true, "distribution": "internal" },
    "preview":     { "distribution": "internal" },
    "production":  { "autoIncrement": true }
  },
  "submit": { "production": {} }
}
```
- env/projectId/URL/키 **전혀 없음** — 순수 빌드 프로파일 스켈레톤.

**비고 (기존 커밋본 `frontend/eas.json` = `4FE29D1B…`, 루트 워킹트리 = `9719A0A3…`)**
- 커밋된 `frontend/eas.json`에는 아래가 **평문**으로 존재(마스킹 표기):
  - `EXPO_PUBLIC_API_BASE_URL = https://saju-backend-<프로젝트번호>.asia-northeast3.run.app/api/v1`
  - `EXPO_PUBLIC_GOOGLE_CLIENT_ID = <프로젝트번호>-<해시>.apps.googleusercontent.com`
  - 둘 다 `EXPO_PUBLIC_*`(클라이언트 번들 노출 전제) → **비밀은 아니나 리터럴 커밋 상태**
- `C:\SAJU\frontend\eas.json`은 커밋본과 **동일(변경 없음)**, `C:\SAJU-mbti-merge\frontend\eas.json`도 **동일 해시** → 트리 간 차이 없음.
- 루트 `eas.json`은 `frontend/eas.json`의 env 제거 축소본 → **중복 관리 위험**(어느 것을 eas가 읽는지 혼동).

**권고**: (a) 루트본 불필요 → `git restore --staged eas.json` 후 미추적 유지, (b) 필요 → **워킹트리 21줄로 재-add**. **빈 blob 커밋 금지.**

---

## 4. 커밋 묶음 제안 (주제별 6개, 실행 순서대로)

> 원칙: ① 복구 불가능한 (A)를 가장 먼저, ② `tsc`를 초록으로 만드는 순서, ③ 삭제 스크립트는 완전 별도·마지막.

**제안 1 — `fix(billing): 결제 후 지갑 갱신 유틸 + verify 응답 타입`** (최우선)
- `frontend/src/store/authStore.ts`
- `frontend/src/api/client.ts`
- 기대 효과: `PaymentModal.tsx` TS2305 2건 + TS2559 1건 해소. **이 묶음 단독 커밋 후 `tsc` 초록 여부 검증 필수.**

**제안 2 — `fix(home): 결제/화면 복귀 시 유저 새로고침 + 1회권 재요청 방지`**
- `frontend/app/(tabs)/home.tsx`
- **선행 필수**: 제안 1 (`refreshUser` import). 단독 커밋 시 컴파일 실패 → **순서 고정**.

**제안 3 — `fix(login): 카카오 로그인 버튼 노출 플래그(기본 off)`**
- `frontend/src/components/SocialLoginModal.tsx` (독립, 순서 무관)

**제안 4 — `feat(poem): 네이티브 배경화면 미리보기/저장`**
- `frontend/src/components/poem/PoemFlipCard.tsx`
- `frontend/src/components/poem/PoemWallpaperShot.tsx` ← **미추적. 반드시 함께 add** (누락 시 런타임 `require` 실패)

**제안 5 — `chore(config): iOS privacyManifests + eas 프로파일`**
- `frontend/app.json`
- `eas.json`(루트) — **빈 blob이 아닌 21줄 내용으로 재-add 확인**
- `frontend/package-lock.json` — 의도한 lock 재생성일 때만 포함(아니면 **커밋 제외**)
- **제외**: 루트 `package.json`/`package-lock.json`/`app.json`(미추적, §5-2)

**제안 6 (분리 필수, 항상 마지막) — `chore(scripts): 사용 종료된 일회성 fix 스크립트 정리`**
- `scripts/02_…` ~ `scripts/31_*.py`, `scripts/fix_provider_ui_context.py` **삭제만**
- `scripts/famous_reports/IU_(이지은).json` 삭제 + `IU_이지은.json` 추가 = **rename 1건**으로 함께
- `scripts/add-purchase-i18n.mjs`(i18n 키 멱등 + `subscriptionManageTelegram`) — 스크립트 성격상 이 묶음. 콘텐츠 주제로 분리하려면 **6b**로.
- 근거: `deploy.ps1`·`docs/*.md`에서 삭제 스크립트 참조 **grep 0건** → 안전
- **절대 섞지 말 것**: `docs/GYEOL_AUDIT.md`, `docs/MBTI_PLAN.md`, `weekly_ready_to_publish/*` → 별도 `docs:` 묶음

**순서 요약**: 1 → 2 → 3 → 4 → 5 → 6

---

## 5. 위험 항목

### 5-1. 비밀값 / 민감정보

| 등급 | 항목 | 내용 |
|---|---|---|
| 낮음 | `frontend/eas.json` (기존 커밋) | `EXPO_PUBLIC_GOOGLE_CLIENT_ID`, `EXPO_PUBLIC_API_BASE_URL` 리터럴. 공개 값이나 저장소 평문 존재 |
| 낮음 | 루트 `app.json` (미추적) | `expo.extra.eas.projectId` UUID 포함 |
| 낮음 | `scripts/validate_famous.py` | `API_BASE`로 **실서버에 익명 토큰 발급 + 인물별 사주 계산 대량 호출** → 운영 부하/오남용 소지 |
| 낮음 | `authStore.ts:158/182` | `EXPO_PUBLIC_KAKAO_CLIENT_SECRET` 참조(값 없음) — 카카오 재활성 시 `EXPO_PUBLIC_` 접두사(번들 노출) 여부 재검토 |
| — | (A) 4개 파일 | **하드코딩 없음** (변수/환경변수만) |

### 5-2. 대용량 / 불필요 산출물

| 항목 | 크기 | 비고 |
|---|---|---|
| `frontend/package-lock.json` | +7,842 / −4,293줄 | 리뷰 불가 노이즈. 성격은 "jest 계열 557개 추가, 버전 변경 0" |
| 루트 `package-lock.json` (미추적) | 12,011 B | `typescript ^7.0.2`만 위한 루트 lock — 앱 빌드 무관, 커밋 시 혼란 |
| `docs/MBTI_PLAN.md` | 33,617 B | 문서(커밋 시 docs 묶음) |
| `content_generator.py` | 11,136 B | 루트 잡파일 의심 → **커밋 대상 아님** |
| `scripts/famous_reports/IU_이지은.json` | 2,991 B | **rename 처리해야 diff 노이즈 0** |

**`frontend/package-lock.json` 상세 (실측)**
- 루트 deps 42 → 45: `@types/jest 30.0.0`, `jest ~30.5.2`, `jest-expo ~58.0.14` 추가 → **`package.json`에 이미 선언된 항목**(워킹트리 `package.json`은 변경 없음)
- 추가 557개 / 삭제 0개 / **버전 변경 0개**
- → 의도 = lock 재생성(누락된 jest 트리 채움). **런타임 의존성 변화 없음**(`npm ci` 재현성 영향 없음). 노이즈가 크므로 **별도 커밋 + 사유 명시** 권장.

### 5-3. 삭제 스테이징 관련 (커밋 사고 위험)

- `scripts/*.py` **26건이 이미 스테이징**됨. 다른 묶음 커밋 시 `git commit -a`·`git add -A`를 쓰면 **원치 않게 함께 커밋**됩니다.
- 스테이징된 **빈 `eas.json`**도 같은 위험(경로 미지정 `git commit` 시 빈 파일 포함).
- **대응**: 항상 경로 지정 커밋(`git commit -- <paths>`) 또는 파일별 `git add`.

### 5-4. 병합(`feat/mbti-contrast-merged` = `8855116`)과 충돌 가능 파일

| 파일 | 위험 | 근거 |
|---|---|---|
| `frontend/package-lock.json` | **높음** | merge 쪽은 jest 트리 빠진 축소본, SAJU 쪽은 557개 추가 → 대량 diff/3-way 충돌 확정 |
| `frontend/app/(tabs)/home.tsx` | **중간~높음** | 1회권 크레딧 UX + 결제 후 갱신 혼재. `credit_used`는 조상 `75fe6d3`, `refreshUser`는 미커밋 → 수동 해결 필요 |
| `frontend/src/api/client.ts` | 중간 | merge 트리와 내용 상이(해시 상이) |
| `frontend/src/store/authStore.ts` | 중간 | merge 트리에 56줄 없음 → 병합 후 **이 묶음 생존 재확인 필수** |
| `frontend/app.json` | 낮음~중간 | merge 쪽에 privacyManifests 없음. `33c2872`/`6b88eec`에서 추가됐다가 현재 트리에서 빠진 이력 |
| `eas.json`(루트) | 낮음 | merge 트리에 루트 `eas.json` 자체가 없음(신규 추가로 병합) |
| `frontend/src/components/poem/PoemFlipCard.tsx` | 낮음 | merge 커밋에서 미변경 |
| `scripts/*`, `docs/*`, `weekly_ready_to_publish/*` | 낮음 | merge 커밋 미접촉 |

### 5-5. 기타 관찰 (조치 아님)

- `C:\SAJU`(`feat/mbti-contrast`)와 `C:\SAJU-mbti-merge`(`-merged`)는 **동일 파일도 해시가 다른 독립 계보**. 이 문서의 (A) 분석은 **`C:\SAJU` 기준**입니다.
- 현 `feat/mbti-contrast-merged` HEAD는 `tsc --noEmit` 오류 3건(`PaymentModal.tsx`) 상태이며, **제안 1 적용 시 해소**될 것으로 예상됩니다(검증 필요).
- `git status`가 `feat/mbti-contrast` 기준으로 **미스테이징**이므로, `C:\SAJU`에서 `git switch`/`pull`은 (A) 코드를 위험에 노출시킵니다.

---

## 6. 즉시 할 일 (권고 — 이 문서에서는 실행하지 않음)

1. **미커밋 (A) 코드를 최우선 커밋**(제안 1·2) — 유일한 복구 불가 자산.
2. 스테이징된 **빈 `eas.json` 처리 결정**(내용 재-add 또는 `restore --staged`).
3. 커밋은 항상 **경로 지정**(`git commit -a` / `add -A` 금지).
4. `scripts` 삭제 묶음은 **마지막에 단독** 커밋.
5. 병합 전 `package-lock.json` **정본 전략**(어느 쪽 lock을 기준으로 할지) 합의.
6. 루트 미추적 `package.json`/`package-lock.json`/`app.json`/`content_generator.py`는 **커밋 제외**하고 `.gitignore` 또는 삭제 검토.

