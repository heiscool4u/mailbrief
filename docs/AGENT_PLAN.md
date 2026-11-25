# 메일 AI 에이전트 화면 (/app) 구현 계획 — 2026-11-26

상태: 계획 확정, 구현 미착수(주간 사용량 86%로 대기). 기능 동결 11-30, 제출 12-04경.

## "와" 포인트 (우선순위)
1. 에이전트가 왼쪽 화면을 직접 움직인다: "광고 다 보관해줘" → 하이라이트 → 보관함 이동 → 되돌리기. 채팅에 도구 호출 과정(계획→호출→결과) 접이식.
2. 선택 메일 맥락 칩: deadline→일정 추가(.ics), draft→답장 초안, LOW→보관, 항상 요약. 첫 메시지는 아침 브리핑.
3. "내 맥 밖으로 안 나감" 배지: 실메일은 로컬 LLM만.
4. (선택) AI 추천 카테고리.

## 기본값
보관·폴더는 앱 내부 가상 상태(Gmail readonly 유지), 일정은 .ics, rules.py 중요도 분류·평가 수치 불변, 개발·데모는 mock.

## 태스크 (★ = 바로 병렬 가능)
| # | 내용 | 파일 | 의존 | 모델 | 완료 기준 |
|---|---|---|---|---|---|
| T1 | `_item`에 priority·body(2000자) 추가, `report.iter_items(context)`로 옛 사이드카 정규화(priority=section code, body=""), serve·__main__._processed_ids가 사용 | report.py, serve.py, __main__.py, tests | - | sonnet | 옛 형식 fixture로 load·serve·weekly 통과 |
| T2★ | categories.py `classify(item)` 규칙 기반(학교/업무/금융/광고/알림/기타) | categories.py, tests | - | sonnet | samples 40통 중 기타 ≤20% |
| T3★ | state.py 가상 폴더·history·undo·사용자 카테고리, `MAILBRIEF_STATE` 또는 ~/Library/Application Support/mailbrief/app_state.json, 0600·os.replace | state.py, tests | - | sonnet | 0600, undo 복구, 깨진 파일 ValueError, 모르는 id 거부 |
| T4★ | ics.py `make_ics(item)` 종일 일정, RFC5545 이스케이프·줄접기, UID=id 해시 | ics.py, tests | - | sonnet | `;`·줄바꿈 제목 OK, deadline 없으면 ValueError |
| T5 | agent.py 도구 + 로컬 전용 LLM + JSON 행동 루프(≤4단계) + 규칙 의도 폴백 + 주입 방어 | agent.py, tests | T1~T4 | opus | 가짜 transport trace, 폴백, 본문 속 지시로 이동 0건, LLM 없이 "광고 다 보관해줘" 동작 |
| T6 | serve.py GET /app + /api/*, `X-Mailbrief-Token` 헤더, JSON·4096 공용 함수, 기존 / · /feedback 유지 | serve.py, tests | T5 | opus | 403/400 검사, chat→undo 왕복 |
| T7 | app.html.j2 2단 레이아웃·탭·채팅·`<details>` trace·애니메이션·undo·칩·브리핑·배지, CSS 토큰·다크모드, textContent만 | templates/app.html.j2 | T6 계약 | sonnet | innerHTML 0건, mock 데모 수동 확인 |
| T8 | (선택) `categories.suggest` + 수락 저장 | categories.py, serve.py, app | T6,T7 | sonnet | 11-29까지 T7 미완이면 버림 |
| T9 | README 절, 슬라이드 2장 추가(총 10장) | README.md, tools/build_slides.py | T7 | sonnet | build_slides 수치 검사 통과 |
| T10 | security-reviewer 1회, eval 결과가 docs/eval_results.md와 동일한지, 데모 리허설 | - | 전부 | opus | CRITICAL/HIGH 0, pytest·ruff |

검증: `.venv/bin/pytest -q | tail -3 && .venv/bin/ruff check .`
데모: `.venv/bin/python -m mailbrief run --source mock && .venv/bin/python -m mailbrief serve` → http://127.0.0.1:8765/app

## 인터페이스
- `Agent(items, state, llm)`; 도구: `list_mails(category, priority, folder="inbox", query)`, `get_mail(id)`, `summarize(id)`(실패 시 사이드카 summary), `move_to_folder(ids, folder)`→action_id, `undo(action_id)`, `make_ics(id)`(URL), `draft_reply(id)`.
- `run(message, selected_id)` → `{"reply","trace":[{step,thought,tool,args,result}],"effects":{highlight,moved,action_id}}`.
- LLM 형식 `{"thought","tool","args"}` 또는 `{"final"}`, llm.extract_json 재사용, tools 파라미터 미사용.
- 안전: LLM엔 메타만(본문은 summarize/draft에서 `_neutralize`한 `<mail>` 블록), move는 사용자 문장에 보관/이동 동사가 있을 때만(서버 판정), ids는 같은 턴 list_mails 결과 안, LOCAL_LLM_URL이 localhost/127.0.0.1/::1일 때만 LLM(아니면 규칙 모드·배지 off), Gemini 경로 없음, 타임아웃 약 15초.
- API(전부 토큰 헤더): `GET /api/mails`(badge·tabs·mails·briefing), `GET /api/mail?id=`(+body·draft·chips), `POST /api/chat {message≤500, selected_id}`, `POST /api/tool {tool,id}`(한 통만), `POST /api/undo`, `POST /api/ics {id}`, (T8) `GET /api/suggestions`, `POST /api/categories`.
- app_state.json: `{"version":1,"folders":{id:folder},"history":[{action_id,ts,moves:[{id,from,to}]}](최근 50),"custom_categories":[{name,match:{domains,keywords}}]}` — id만, 제목·본문 없음.

## 위험
1. 주입·오동작 일괄 이동 → 서버 판정·화이트리스트·undo, 주입 fixture 회귀 테스트.
2. 데모 중 LLM 지연/중단 → 짧은 타임아웃, 규칙 폴백으로 같은 시나리오 완주, trace에 "규칙 모드".
3. 일정 → T2·T3·T4 먼저 병렬, T8은 버릴 수 있음.
