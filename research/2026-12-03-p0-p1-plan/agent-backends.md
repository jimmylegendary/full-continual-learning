# 조사 기록: 구독 agent 제품을 P0의 참고 층으로 쓰는 방법 (2026-12-03)

**상태 라벨:** 이 기록은 2026-12-03의 조사 기록이다. 문헌에서 옮긴 것은 **LITERATURE**(확인 수준을 항목마다 적었다), 설계 제안은 **PROPOSAL**, 수치 어림은 **ESTIMATE**다. 구현, 학습, 실험은 없다(**NOT RUN**). 계획 문서 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)와 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)가 이 기록의 절을 번호로 가리킨다. 색인은 [2026-12-03-p0-p1-plan.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan.md)에 있다.

작성: 2026-12-03 / 확인일: 별도 표기가 없으면 모두 2026-12-03 / 호스트: Claude Code 2.1.332, codex-cli 0.173.0, agy 1.5.14

## 한눈에 보기

1. 결론: 구독 agent로 P0의 층 R을 돌릴 수 있다. 추가 금전 비용은 없고, 드는 것은 주간 한도다. 단 「같은 기반」 비교는 아니므로 참고선으로만 쓴다.
2. 두 제품 모두 무인 호출·JSON 출력·도구 제한이 공식 문서로 확인된다. Claude는 stream-json의 호출별 usage, Codex는 rollout의 token_usage_record가 「호출마다 context 길이」의 원천이다.
3. Codex `exec --json`의 turn.completed.usage는 turn 값이 아니라 thread 누적값이다(소스 확인). 그리고 `--ephemeral`이면 호출별 기록이 사라진다. 측정 run에서는 `--ephemeral`을 쓰지 않는다(제안).
4. 고정 overhead가 D보다 크다. Codex는 짧은 prompt에도 입력 28,216 token이 든다(계획 작성자 실측). 규모 S(D 2K\~64K)에서는 제품의 context 한도(Claude 1M, Codex 828,400)의 0.2\~8%라서 「한도 근처/초과」 칸을 층 R에서 만들 수 없다.
5. 제품의 자동 compaction은 규모 S에서 거의 발동하지 않는다. Claude는 창 최소값이 100k다. 우회는 CLAUDE_AUTOCOMPACT_PCT_OVERRIDE(Claude), model_auto_compact_token_limit(Codex)이며 둘 다 spike에서 확인해야 한다.
6. 공식 정책: Anthropic은 「Pro·Max의 한도는 ordinary, individual usage를 가정한다」고 쓰고, Agent SDK 개발자에게는 API 키를 권한다. 본인 구독으로 unmodified 바이너리를 로그인해 쓰는 것은 막지 않는다고 쓴다. 선례(LongMemEval-V2)는 이 위험 때문에 구독 대신 API를 썼다. → 사용자 판단 사항.
7. 반증(PROPOSAL B): Antigravity 공식 약관(Prohibited conduct 절)은 「Antigravity CLI in headless mode」를 명시적으로 허용한다. 호스트의 「agy 무인 호출 금지」는 약관 때문이 아니라 운영 판단이다. 그래도 소수 수동 run 권고는 유지한다.
8. 가장 큰 불확실성: 구독 한도가 token을 어떻게 가중하는지 공개돼 있지 않다. run당 소비율은 spike 뒤 Δused_percent(Codex)와 `/usage`·rate_limit_event(Claude)로 실측해야 한다. 이 문서의 예산 수치는 어림이다.
9. 계획 문서가 가져갈 것: A2 명령 틀, A3 추출 대응표, A4 점검표, A5 식과 하루 상한 규칙, A7 spike 17호출 설계, 문구 제안(A6). 선례 논문 4편(S210, S173, S211, S212)은 「버전·effort·timeout 고정과 반복 실행」을 공통으로 보고했다.

(주의) 이 문서의 「제안」은 작성자의 제안이고, 「어림」은 계산식이 붙은 추정이며, 「실측(로컬)」은 이 호스트의 세션 기록에서 필드 이름과 기록의 구조를 확인한 것이다. 대화 본문·경로·이름과 사용량의 실제 값(건수, 분포, 사용률, 플랜)은 옮기지 않았다.

## 0. 한 일과 한계

| 항목 | 내용 |
|---|---|
| 읽은 공식 문서 | Claude Code: CLI reference, headless, costs, prompt-caching, model-config, context-window, debug-your-config, errors, env-vars, permissions, tools-reference, agent-sdk(typescript, cost-tracking, streaming-vs-single-mode), legal-and-compliance. Codex: noninteractive, config-reference, cli/reference, agent-approvals-security, permissions, pricing, guides/agents-md, auth/ci-cd-auth, sdk. Antigravity: terms, docs/cli/headless, docs/plans |
| 읽은 소스 | openai/codex main: codex-rs/exec/src/exec_events.rs, exec/src/event_processor_with_jsonl_output.rs, app-server-protocol/src/protocol/v2/thread.rs (코드 열람) |
| 읽은 로컬 기록 | Codex의 rollout 파일과 Claude Code의 세션 기록 파일에서 필드 이름과 기록의 구조만 (계산 스크립트는 python3 -I로 실행) |
| 읽은 논문 | S210, S173, S211, S212 (본문 일부), S213은 2차 출처 |
| 하지 않은 것 | claude·codex·agy로 모델 호출 0회. agy는 `--help`와 `--version`만 실행했다(`--version`은 지시문의 「--help만」보다 한 단계 넓다. 모델 호출은 아니다). 자격 증명 파일은 읽지 않았다. 저장소는 건드리지 않았다. |
| 읽지 못한 것 | OpenAI 이용약관 원문, Anthropic Consumer Terms 원문(legal 페이지의 요약 문구만 읽었다). Codex의 `codex debug prompt-input`·`codex debug models --bundled`는 모델 호출이 아닌 로컬 출력으로 보이나 확인하지 못해 실행하지 않았다(A7에 둔다). Terminal-Bench 논문 본문(2차 출처만) |
| 한계 | 문서는 2026-12-03 시점이다. 제품은 자주 바뀐다(예: Claude의 자동 compaction 창이 버전마다 다르다, 아래 A1). 모든 값은 spike(A7)에서 이 호스트의 버전으로 다시 확인해야 한다. |

## A1. 공식 문서 확인

### A1.1 Claude Code (공식 문서 base: https://code.claude.com/docs/en/ — 이하 「CC문서/&lt;쪽>」)

| 항목 | 확인한 사실 | 출처 | 확인 수준 |
|---|---|---|---|
| 무인 모드 | `claude -p`. 성공이면 exit 0, 실행 중 실패(인증 없음 등)는 stdout에 result로 찍힌다. stdin 입력 상한 10MB(넘으면 오류) | CC문서/headless | 공개 페이지 |
| 출력 형식 | `--output-format` `text` 또는 `json` 또는 `stream-json`. json은 result·session_id·usage 등. stream-json은 줄마다 JSON, `--verbose`가 필요하고 `--include-partial-messages`로 delta를 받는다 | CC문서/headless | 공개 페이지 |
| stream-json 메시지 | system/init(model, tools, mcp_servers, plugins, capabilities), assistant(message=BetaMessage: id, model, stop_reason, usage), user, system/api_retry, system/compact_boundary, rate_limit_event, result. result는 turn마다 하나다 | CC문서/headless, agent-sdk/typescript (SDKResultMessage, SDKCompactBoundaryMessage, SDKRateLimitEvent) | 공개 페이지 |
| result 필드 | subtype(success, error_max_turns, error_during_execution, error_max_budget_usd, error_max_structured_output_retries), is_error, api_error_status, num_turns, duration_ms, duration_api_ms, ttft_ms, stop_reason, terminal_reason(completed, max_turns, blocking_limit, prompt_too_long, model_error, api_error, budget_exhausted, structured_output_retry_exhausted 등), total_cost_usd, usage, modelUsage, permission_denials, structured_output, errors | CC문서/agent-sdk/typescript#sdkresultmessage | 공개 페이지 |
| usage 범위 | `usage`는 main loop만(하위 agent·보조 호출 제외, streaming-input에서는 turn별). `modelUsage`는 compaction 등 내부 호출과 하위 agent를 포함한 모델별 합계이며 streaming-input에서는 call 전체의 누적. 문서는 「token/비용 집계는 modelUsage를 쓰라」고 쓴다 | 같은 곳, CC문서/agent-sdk/cost-tracking | 공개 페이지 |
| 호출별 usage 주의 | 병렬 tool 호출이면 같은 message.id가 여러 번 나오며 usage가 같다(한 번만 센다). 「per-step output_tokens는 placeholder」이므로 출력 token은 result에서 읽으라고 한다. 입력·cache token은 per-step 값이 정확하다고 쓴다 | CC문서/agent-sdk/cost-tracking | 공개 페이지 |
| 로컬 확인 | 로컬 transcript에서 같은 message.id가 여러 줄에 되풀이해 나오고(대부분의 id가 2번 이상), 그 usage는 모두 동일했다(불일치 0). 단 transcript의 output_tokens가 최종값인지 placeholder인지는 이 확인으로 알 수 없다 → spike C7 | 실측(로컬) | 실측(로컬) |
| --safe-mode | CLAUDE.md, skill, plugin, hook, MCP, custom command·agent, output style, keybinding, auto memory, workflow, LSP, status line을 끈다. 인증·모델 선택·내장 도구·권한은 정상. 관리형(managed) 설정의 정책·hook은 남는다. Sets CLAUDE_CODE_SAFE_MODE | CC문서/cli-reference, debug-your-config | 공개 페이지 |
| --bare | hook·skill·plugin·MCP·memory·CLAUDE.md 자동 탐색을 건너뛴다. 단 OAuth를 읽지 않으므로 구독으로는 못 쓴다(API 키 필요) | CC문서/headless | 공개 페이지 |
| --restricted | 평가 harness용. WebFetch와 명령·코드를 실행하는 내장 도구를 뺀다. 내장 파일 도구를 working directory로 한정한다. managed settings와 --settings만 읽는다. bypassPermissions 거부. v2.1.248 이상. 뺀 도구는 `--tools`에 이름으로 다시 넣을 수 있다 | CC문서/cli-reference | 공개 페이지 |
| --setting-sources | user, project, local 중 쉼표 목록. 「빈 값」의 동작은 문서에 명시 없음 | CC문서/cli-reference | 공개 페이지 |
| --system-prompt | 기본 system prompt 전체를 대체한다. 대체하면 git status snapshot도 사라진다. `--append-system-prompt`는 기본 지시를 유지한다. `--exclude-dynamic-system-prompt-sections`는 대체와 함께 쓰면 무시된다 | CC문서/cli-reference, headless | 공개 페이지 |
| 남는 기본 지시 | 대체해도 도구 정의는 남는다(`--tools ""`로 비운다). 계획 작성자 실측: system prompt 짧은 문장 + 도구 없음이면 입력이 2 + cache_creation 749 token이었다. 도구를 켠 상태의 overhead는 미확인(→ spike C2) | 계획 작성자 실측 + 문서 | 부분 |
| 도구 제한 | `--tools ""`(전부 끔), `--tools "Read,Grep"`(목록), `--allowedTools`(승인만), `--disallowedTools`(제거). EndConversation은 다른 도구가 남으면 못 지운다. 내장 Glob·Grep은 Linux에서 기본 집합에 없다(이름으로 지정하면 켜지는지는 spike) | CC문서/cli-reference, tools-reference | 공개 페이지 |
| 경로 규칙 | `Edit(path)` deny·allow 규칙이 Write를 포함한 모든 내장 편집 도구에 적용된다. Grep·Glob은 `Read(path)` 규칙으로 막는다(`Grep(path)` 규칙은 동작하지 않는다고 명시). 상대경로는 cwd 기준 | CC문서/permissions | 공개 페이지 |
| 구조화 출력 | `--json-schema`(print 전용). 결과는 `structured_output` 필드. 유효한 구조화 출력 없이 끝나면 필드가 없다. 재시도가 소진되면 subtype error_max_structured_output_retries. `format` 키워드는 검증하지 않는다 | CC문서/headless | 공개 페이지 |
| 여러 turn | (가) `--input-format stream-json`: 한 프로세스에 줄마다 `{"type":"user","message":{"role":"user","content":[{"type":"text","text":...}]}}`를 넣으면 turn마다 result가 나온다. (나) `--session-id <UUID>` + `--resume`: turn마다 새 프로세스. `--resume`한 호출의 total_cost_usd·modelUsage는 세션 누적(합산하면 이중 계산) | CC문서/headless, agent-sdk/streaming-vs-single-mode, cost-tracking | 공개 페이지 |
| 세션 저장 | `--no-session-persistence`(print 전용): 디스크에 안 남고 resume 불가. 켜 두면 Claude Code의 세션 기록 폴더 아래에 작업 폴더 이름으로 쌓인다 | CC문서/cli-reference | 공개 페이지 |
| 자동 compaction | 창이 차면 대화 기록을 요약해 교체한다. 요약 요청은 별도 API 호출이다(system prompt·도구·기록을 그대로 보내고 끝에 요약 지시를 붙인다). 기록: `system/compact_boundary`(compact_metadata.trigger auto&#124;manual, pre_tokens). 로컬 transcript에는 trigger, preTokens, postTokens, cumulativeDroppedTokens, durationMs, preservedSegment 키가 있다 | CC문서/prompt-caching#compacting-the-conversation, agent-sdk/typescript, 로컬 | 공개 페이지 + 실측(로컬) |
| compaction 창 | 기본: 1M 창 모델(Fable, Sonnet 5 이상, Haiku 5.5, Opus 4.7 이상)은 「auto」= 약 400K에서 compaction(약 367K에서 발동, 문서). 버전·서버 조정에 따라 바뀐다(「Anthropic이 모델별로 조정」). 로컬 transcript의 compaction 기록에서는 pre_tokens가 400K보다 훨씬 큰 경우가 대부분이었다. 즉 기본값은 버전과 설정에 따라 다르므로 반드시 명시 설정한다 | CC문서/model-config, 로컬 | 공개 페이지 + 실측(로컬) |
| compaction 통제 | `--autocompact` `auto` 또는 `tokens`(최소 100k, v2.1.221+, 모든 설정을 이긴다). env `CLAUDE_CODE_AUTO_COMPACT_WINDOW`(100000 이상, 가장 우선), `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`(창의 몇 %에서 발동할지 1~100), `DISABLE_AUTO_COMPACT=1`(자동만 끔, 수동 /compact는 유지), `DISABLE_COMPACT=1`(전부 끔). `CLAUDE_CODE_DISABLE_1M_CONTEXT=1`이면 1M 모델도 200K 창으로 취급 | CC문서/model-config, env-vars | 공개 페이지 |
| 수동 /compact | `/compact [지시]`는 대화형 명령이다. `-p`에서 prompt로 보내 동작하는지는 문서에 명시 없음(result의 local_command 설명에 `/compact`가 예로 나온다) → spike C5 | CC문서/commands, agent-sdk/typescript | 명시 없음 |
| prompt cache | 접두 일치 방식. 모델마다 cache가 따로이고, 모델 전환·도구 정의 변경·compaction이 cache를 무효화한다. cache 범위는 사실상 「한 기계 + 한 디렉터리」 | CC문서/prompt-caching | 공개 페이지 |
| cache TTL | 구독 + 플랜 한도 안: main conversation(`-p` 포함)은 1시간, 그 밖(하위 agent, compaction, 제목 등)은 5분. 사용량 크레딧·API 키·클라우드는 main도 5분. `CLAUDE_CODE_PROMPT_CACHE_TTL=5m` 또는 `1h`, `FORCE_PROMPT_CACHING_5M=1`로 고정. 확인: result.usage.cache_creation의 ephemeral_1h_input_tokens·ephemeral_5m_input_tokens | CC문서/prompt-caching | 공개 페이지 |
| 모델 ID | 별칭(haiku, sonnet, opus, fable)은 시간이 지나면 가리키는 모델이 바뀐다. 이 호스트 버전 기준 sonnet=Sonnet 5.5, haiku=Haiku 5.5, opus=Opus 5.5, fable=Fable 5.2. 고정은 전체 이름(예: claude-haiku-5-5)으로 한다 | CC문서/model-config (version history) | 공개 페이지 |
| 모델 자동 전환 | (1) 안전 분류기가 request를 flag하면 fallback 모델로 다시 실행한다(Sonnet 5.5는 사이버 → Sonnet 5, 생물 → 거부). `switchModelsOnFlag: false`로 막는다. (2) 가용성 fallback: `--fallback-model`을 주지 않으면 없다. 로컬 transcript에 system 부분 유형 `model_refusal_fallback`이 있다(유형의 존재만 확인) | CC문서/model-config, 로컬 | 공개 페이지 + 실측(로컬) |
| context 창 | 1M 기본: Fable, Sonnet 5 이상, Haiku 5.5, Opus 4.7 이상. Haiku 5.5는 API에서 100K 넘는 prompt가 더 비싸다(구독에는 무관). 계획 작성자 실측: haiku의 modelUsage.contextWindow = 1,000,000. 출력 한도는 modelUsage.maxOutputTokens 필드에서 읽는다(문서 본문에서 수치는 찾지 못했다) | CC문서/model-config, 계획 작성자 실측 | 공개 페이지 |
| effort·thinking | `--effort` `low` 또는 `medium` 또는 `high` 또는 `xhigh` 또는 `max`. Fable 5.2·Opus 5.5·Sonnet 5.5·Haiku 5.5의 기본은 medium. Sonnet 5 이상·Haiku 5.5·Fable·Opus 4.7 이상은 adaptive reasoning만 쓰며 끌 수 없다(MAX_THINKING_TOKENS=0도 무효). thinking token은 output_tokens에 이미 포함된다(modelUsage.thinkingTokens는 내역) | CC문서/model-config, agent-sdk/typescript#modelusage | 공개 페이지 |
| 구독 한도 구조 | Pro·Max는 5시간 창 + 주간 한도, Claude와 Claude Code가 같은 한도를 공유한다(Ultra는 주간, 검증된 Ultra는 5시간 창 없음). 한도에 닿으면 `You've hit your session limit · resets ...`/`weekly limit`. 세션·주간 한도는 모델 전환으로 못 푼다 | CC문서/errors#usage-limits, Claude Help Center 11145838 | 공개 페이지 |
| 한도 확인 | (a) `/usage`: 구독자에게 plan usage bar. (b) `/usage`를 prompt로 보내면 assistant 메시지의 `usage_report`(rate_limits.limits[]: kind, group, percent, resets_at, severity)로 구조화돼 온다(Agent SDK 0.3.273 이상, 실험적 형식, 구독 OAuth 범위 필요). (c) stream-json의 `rate_limit_event`(status allowed&#124;allowed_warning&#124;rejected, resetsAt, utilization). 퍼센트의 분해능은 문서에 명시 없음 | CC문서/costs, agent-sdk/typescript | 공개 페이지 |
| 재시도 | 429·529 등은 자동 재시도(기본 최대 10회). 재시도는 `system/api_retry` 이벤트(attempt, max_retries, retry_delay_ms, error_status, error)로 보인다. `CLAUDE_CODE_MAX_RETRIES`로 줄이고 `CLAUDE_CODE_RETRY_WATCHDOG=1`이면 한도까지 기다린다 | CC문서/headless, errors | 공개 페이지 |
| 무인 사용 정책 | 「Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK.」 「OAuth authentication is intended exclusively for purchasers of ... subscription plans and is designed to support ordinary use of Claude Code and other native Anthropic applications.」 「Developers building products or services ... including those using the Agent SDK, should use API key authentication.」 「Nor does it prevent an end user from signing in to the unmodified Claude Code binary with their own Claude subscription」. 무인(-p) 사용을 명시적으로 금지하거나 허용하는 문장은 찾지 못했다 | CC문서/legal-and-compliance | 공개 페이지 |
| API 키 혼입 | 환경에 ANTHROPIC_API_KEY가 있으면 구독이 아니라 API 과금으로 간다(Help Center). 429 오류 설명에도 「stray ANTHROPIC_API_KEY」 경고가 있다 | Help Center 11145838, CC문서/errors | 공개 페이지 |

### A1.2 Codex CLI (공식 문서 base: https://developers.openai.com/codex/ — 이하 「CX문서/&lt;쪽>」, 소스 https://github.com/openai/codex)

| 항목 | 확인한 사실 | 출처 | 확인 수준 |
|---|---|---|---|
| 무인 모드 | `codex exec`(단축 `codex e`). 기본 sandbox는 read-only. 진행은 stderr, 최종 메시지만 stdout. stdin이 pipe이고 prompt 인자도 있으면 stdin은 `<stdin>` 블록으로 덧붙는다. `-`면 stdin이 prompt. git 저장소가 아니면 `--skip-git-repo-check`가 필요 | CX문서/noninteractive | 공개 페이지 |
| 이벤트 | `--json`이면 JSONL: thread.started{thread_id}, turn.started, turn.completed{usage}, turn.failed{error}, item.started/updated/completed, error. item 종류: agent_message, reasoning, command_execution, file_change, mcp_tool_call, collab_tool_call, web_search, todo_list, error | CX문서/noninteractive, exec_events.rs | 공개 페이지 + 코드 열람(codex-rs/exec/src/exec_events.rs) |
| usage의 뜻 | turn.completed.usage = {input_tokens, cached_input_tokens, cache_write_input_tokens, output_tokens, reasoning_output_tokens}. 소스상 이 값은 thread 토큰 사용량의 `total`(thread 누적)이다. 따라서 turn별 값은 이웃한 turn.completed의 차이로 구한다. 한 turn 안의 요청별 값은 이 출력에 없다 | codex-rs/exec/src/event_processor_with_jsonl_output.rs (usage_from_last_total), app-server-protocol/.../thread.rs (ThreadTokenUsage{total,last,model_context_window}) | 코드 열람 |
| input_tokens | cached를 포함한 값으로 보인다(계획 작성자 실측 28,216 중 cached 13,952, OpenAI 관례). 문서에 정의 문장은 찾지 못했다 | CX문서/noninteractive 예시 | 부분 |
| 모델 재배정 | exec의 JSON에 `model rerouted: A -> B (이유)`가 error item으로 찍힌다 | event_processor_with_jsonl_output.rs | 코드 열람 |
| rollout 파일 | Codex의 세션 기록 폴더 아래 `YYYY/MM/DD/rollout-*.jsonl`. `--ephemeral`이면 남지 않는다. 로컬 기록의 줄 유형: session_meta, turn_context(model, effort, cwd, sandbox_policy, ...), event_msg(token_count, task_started, task_complete, turn_aborted, ...), response_item, **token_usage_record**, compacted, world_state | 실측(로컬) | 실측(로컬) |
| 호출별 기록 | `token_usage_record.payload` = {thread_id, turn_id, session_id, response_id, usage, turn_token_usage, thread_token_usage}. usage는 요청 1건의 {input_tokens, cached_input_tokens, cache_write_input_tokens, output_tokens, reasoning_output_tokens, total_tokens}. 로컬 기록에서 token_usage_record의 건수와 total_tokens가 바뀐 token_count의 건수가 일치했다. 즉 response_id 하나가 요청 1건이다 | 실측(로컬) | 실측(로컬) |
| token_count | `event_msg/token_count.payload` = {info{last_token_usage, total_token_usage, model_context_window, last_usage_includes_reasoning}, rate_limits{limit_id, limit_name, plan_type, primary{used_percent, window_minutes, resets_at}, secondary, credits, individual_limit, rate_limit_reached_type, spend_control_reached}}. info는 null일 수 있다. 같은 token_count가 total 변화 없이 반복되므로 호출 수를 세려면 token_usage_record나 total 변화로 센다 | 실측(로컬) | 실측(로컬) |
| 로컬 확인 | 요청 1건의 context 길이는 last_token_usage.input_tokens에 있다. agent 세션에서는 입력의 대부분이 cache 읽기다(어림으로 99% 안팎). model_context_window 필드에 모델의 창 크기가 적힌다(예: 828,400) | 실측(로컬) | 실측(로컬) |
| 설정 키 | `-c key=value`(TOML), `--ignore-user-config`(config.toml 무시, 인증은 CODEX_HOME에서), `--ignore-rules`, `-m`, `-C`, `--output-schema`, `-o`, `--enable/--disable <feature>`, `--skip-git-repo-check`, `--strict-config`. 키: `model`, `model_reasoning_effort`(low..max, ultra), `model_reasoning_summary`, `model_context_window`, `model_auto_compact_token_limit`, `model_auto_compact_token_limit_scope`(total&#124;body_after_prefix), `compact_prompt`, `experimental_compact_prompt_file`, `model_instructions_file`(내장 지시 대체), `developer_instructions`, `project_doc_max_bytes`, `tool_output_token_limit`, `web_search`(disabled&#124;cached&#124;indexed&#124;live), `service_tier`, `history.persistence`, `hide_agent_reasoning`, `skills.include_instructions`, `skills.bundled.enabled` | CX문서/config-reference, cli/reference, `codex exec --help`(로컬) | 공개 페이지 + 로컬 help |
| 줄일 수 있는 기능 | `features.shell_tool`(명령 실행 도구, 기본 켜짐), `features.multi_agent`(하위 agent 도구, 기본 켜짐), `features.goals`(자동 이어가기, 기본 켜짐), `features.apps`(기본 켜짐), `features.memories`(기본 꺼짐), `features.view_image`, `features.unified_exec`, `features.fast_mode`, `features.rollout_budget`(개발 중). 이들이 내장 지시·도구 정의의 28K token을 얼마나 줄이는지는 문서에 명시 없음 → spike X1 | CX문서/config-reference | 공개 페이지 |
| AGENTS.md | 전역(`$CODEX_HOME/AGENTS.override.md` → `AGENTS.md`)과 프로젝트(git 루트에서 cwd까지)를 읽는다. 합계 상한 `project_doc_max_bytes`(기본 32 KiB). 빈 폴더(git 아님, 파일 없음)에서 돌리면 프로젝트 지시가 없다. 전역은 `--ignore-user-config`가 config.toml만 건너뛰는지 AGENTS.md도 건너뛰는지 문서에 명시 없음 → CODEX_HOME 분리 또는 spike | CX문서/guides/agents-md, cli/reference | 공개 페이지 |
| 자동 compaction | 임계값 `model_auto_compact_token_limit`(설정 안 하면 모델 기본). 로컬 rollout의 `compacted` 줄의 키: message, replacement_history, retained_context, window_number, window_id, previous_window_id, compaction_response_id, latest_token_usage_record 등. compaction 직전 마지막 요청의 input은 창의 약 92\~95%였다 | CX문서/config-reference, 실측(로컬) | 공개 페이지 + 실측(로컬) |
| sandbox | `-s` `read-only` 또는 `workspace-write` 또는 `danger-full-access`. workspace-write는 cwd(workspace roots)와 임시 폴더에 쓰고 네트워크는 기본 꺼짐(`sandbox_workspace_write.network_access`). .git·.codex는 쓰기 금지 | CX문서/agent-approvals-security | 공개 페이지 |
| 권한 프로필(beta) | `[permissions.<이름>.filesystem]`에 경로별 `read` 또는 `write` 또는 `deny`를 줄 수 있다. 내장 `:minimal`(플랫폼·runtime 경로), `:workspace_roots`. 「beta」로 표시돼 있다. 이것으로 작업 폴더 밖 읽기를 막을 수 있는지는 문서상 가능하나 실행으로 확인하지 못했다 → spike X2 | CX문서/permissions | 공개 페이지 |
| 구독 한도 | 호출별 기록의 rate_limits에 창별 사용률(primary와 secondary의 used_percent, window_minutes)이 적힌다. used_percent는 정수다. 창의 구조(5시간 창, 주간 창)는 플랜에 따라 다르다(공식 문서: 5시간 창이 없는 플랜이 있고, 그 밖의 플랜은 5시간 창 추정치(모델별 메시지 수 범위)와 주간 한도를 둔다). 확인: CLI의 `/status`, 대시보드 https://chatgpt.com/codex/settings/usage | CX문서/pricing, 실측(로컬) | 공개 페이지 + 실측(로컬) |
| 무인 사용 정책 | 공식 문서의 기본 권고는 「API key auth」다. 「Use ChatGPT-managed auth in CI/CD (advanced)」: 「trusted runners」, 「only one machine or serialized job stream will use a given auth.json copy」, 공개·오픈소스 저장소에는 쓰지 말 것. 구독 로그인으로 연구 실험을 자동 실행하는 것을 직접 다루는 문장은 찾지 못했다. OpenAI 이용약관 원문은 읽지 못했다(미확인) | CX문서/noninteractive, auth/ci-cd-auth | 공개 페이지 |
| SDK·app-server | `@openai/codex-sdk`(TypeScript)·`openai_codex`(Python): `thread.run()`을 같은 thread에서 반복해 여러 turn을 한 프로세스에서 넣을 수 있다. app-server는 `thread/tokenUsage/updated` 알림(total, last, model_context_window)을 내므로 호출별 context 길이를 실시간으로 얻을 수 있다(소스 열람) | CX문서/sdk, thread.rs | 공개 페이지 + 코드 열람 |

### A1.3 Antigravity CLI (agy 1.5.14) — 호출하지 않았다. 공식 문서와 `agy --help`만 읽었다.

| 항목 | 확인한 사실 | 출처 | 확인 수준 |
|---|---|---|---|
| print 모드 | `-p/--print/--prompt`. 응답은 stdout, 오류·진행은 stderr. `--output-format` `text` 또는 `json` 또는 `stream-json`, `--input-format stream-json`(turn마다 result), `--json-schema`, `--model`, `--effort`, `--agent`, `--continue`, `--conversation <id>`, `--print-timeout`(기본 0 = 무제한), `--sandbox`, `--settings`, `--mode`, `--dangerously-skip-permissions`. 도구를 끄는 전용 플래그는 `--help`에 없다 | `agy --help`(로컬), https://antigravity.google/docs/cli/headless.md | 공개 페이지 + 로컬 help |
| json 봉투 | conversation_id, status, response, error, duration_seconds, num_turns, structured_output, json_schema, usage{input_tokens, output_tokens, thinking_tokens, cache_read_tokens, total_tokens}. stream-json은 init, step_update(step마다 usage 가능), result. streaming-input에서는 num_turns·usage·duration이 세션 누적 | headless.md | 공개 페이지 |
| 권한 | 사람 승인 없음. `agy -p`는 기본 auto 모드(1.5.7+). 승인이 필요한 행동은 soft-deny(exit 0, stderr 안내). 허용 규칙은 Antigravity CLI의 사용자 설정 파일(settings.json)의 permissions.allow | headless.md | 공개 페이지 |
| 인증 | 캐시된 자격 증명 사용. 한 번 대화형으로 로그인해야 한다 | headless.md | 공개 페이지 |
| 한도 | Ultra는 5시간마다 갱신 + 주간 한도, 모델별 기본 quota, 초과분은 AI credit(구매·프로모션)로 갈 수 있고 「AI Credit Overages」 설정이 「Never use AI credits automatically」/「Always use ...」다. 확인은 Settings 페이지. 수치는 비공개 | https://antigravity.google/docs/plans | 공개 페이지 |
| 약관(핵심) | 「Do not abuse ... (a) using entitlements or credentials (such as OAuth tokens) provided by the Antigravity service directly within third-party software, tools, or services outside the official Antigravity runtime; (b) modifying or bypassing the Antigravity runtime, or repurposing the Antigravity harness to act as a raw model proxy ...; or (c) sharing, pooling, or reselling individual entitlements across multiple users. However, running the unmodified Antigravity harness through its supported interfaces—such as wrapping it with a third-party UI (e.g., via agent client protocol), calling it as a tool or subagent from another harness, using the Antigravity CLI in headless mode, or configuring it through supported customization and extension mechanisms ...—is permitted. Violations may result in suspension of your Antigravity access with an appeal path for re-enablement. This will have no impact on your broader Google account.」 (절 번호 표기와 발효일은 페이지 텍스트에서 찾지 못했다. 원문 페이지를 curl로 받아 문장을 직접 대조했다) | https://antigravity.google/terms | 공개 페이지(원문 대조) |
| 커뮤니티 | 약관 외의 자동화 관련 공식 문구(FAQ)는 찾지 못했다. 포럼에는 제3자 도구로 구독 로그인을 쓴 계정의 「service disabled」 정지 보고가 많다. 공식 답변은 없다(Google 직원 응답 없음). 이것은 2차 출처다 | https://discuss.ai.google.dev/ (검색 결과) | 2차 출처 |
| 알려진 문제 | GitHub issue #76(비TTY에서 stdout 누락), #318(비TTY에서 hang)이 보고돼 있다. 어느 버전에서 고쳐졌는지 확인하지 못했다 | https://github.com/google-antigravity/antigravity-cli/issues (검색 결과) | 2차 출처, 본문 미열람 |

## A2. arm과 호출 방법의 대응표 (층 R)

공통 원칙 (제안)

- 한 호출 = 한 프로세스, 빈 작업 폴더(run마다 새로 만든 임시 작업 폴더 `<run_id>/work`)에서 실행한다. harness(런처)는 fcl-runtime 바깥의 얇은 스크립트이며 원시 stdout·stderr·종료 코드·시작·종료 시각을 그대로 저장한다.
- D, Q는 같은 생성기에서 나온 같은 텍스트를 모든 arm·제품에 준다. 제품마다 tokenizer가 다르므로 D의 크기는 공통 tokenizer token 수로 정하고, 제품별 token 수도 함께 적는다.
- 답의 형식은 JSON schema로 고정한다: {"answer": string, "status": "answer"|"hold"|"unavailable"}. 채점은 evaluator가 한다.
- 모델 ID, effort는 제품마다 하나로 고정한다(고르는 것은 계획 작성자). 이하 `<MODEL_C>`, `<EFFORT_C>`, `<MODEL_X>`, `<EFFORT_X>`로 쓴다.

### A2.1 Claude Code 명령 틀

공통 환경 변수(제안):

```
env -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_BASE_URL -u CLAUDE_CODE_USE_BEDROCK -u CLAUDE_CODE_USE_VERTEX \
    DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_CRON=1 CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1 DISABLE_AUTO_COMPACT=1 \
    claude ...
```

(DISABLE_AUTO_COMPACT는 compaction을 시험하지 않는 arm에서만 켠다. 그래야 몰래 compaction이 일어나 「불가」가 가려지는 일이 없다.)

공통 플래그: `--model <MODEL_C> --effort <EFFORT_C> --safe-mode --strict-mcp-config --disable-slash-commands --settings '{"switchModelsOnFlag":false,"idleCompaction":false}' --output-format json --no-session-persistence`

(--settings가 --safe-mode와 함께 적용되는지는 문서에 명시 없음 → spike C1·C2에서 init 이벤트로 확인)

| arm | 명령 틀 | 통제할 수 있는 것 | 통제 못 하는 것·메모 |
|---|---|---|---|
| base | `cd $RUN; claude -p "$Q" <공통> --tools "" --system-prompt "$SYS" --json-schema "$SCHEMA" --max-turns 4` | system prompt 전체, 도구 없음, 출력 형식 | 모델의 사전 지식. json-schema가 도구(StructuredOutput 따위)를 추가해 overhead가 늘 수 있다 → spike C1 |
| ctx-full | `cat prompt.txt`의 출력을 `claude -p <공통> --tools "" --system-prompt "$SYS" --json-schema "$SCHEMA" --max-turns 4`에 넘긴다 (prompt.txt = D 전체 + Q). 질문마다 호출을 따로 하고 D를 매번 같은 접두로 둔다(cache 재사용) | D 전체가 한 호출에 들어간다. 한도 초과는 terminal_reason `prompt_too_long`으로 기록해 「불가」로 센다 | 제품의 창이 1M이라 규모 S에서는 초과가 없다. 초과 시험이 필요하면 `CLAUDE_CODE_DISABLE_1M_CONTEXT=1`로 창을 200K로 줄인다(규모 L에서만 의미). 입력 상한 10MB |
| ctx-compact (가) harness 요약 | 조각 묶음(c token)마다 한 호출: `claude -p "<이전 요약 + 새 조각, 요약은 N token 이내>" <공통> --tools "" --json-schema '{"type":"object","properties":{"summary":{"type":"string"}},"required":["summary"],"additionalProperties":false}'`. 마지막 요약 + Q로 질문마다 한 호출 | 요약 길이 상한(harness가 공통 tokenizer로 세고, 넘으면 1회 재요약, 그래도 넘으면 실패), 묶음 크기, 요약 prompt | 모델이 쓰는 thinking token은 요약 길이와 별개다. 호출마다 제품 고정 overhead가 붙는다(Claude 약 0.75K). 같은 기반 층의 `ctx-compact`와 같은 절차다 |
| ctx-compact (나) 제품 자동 compaction | 한 프로세스: `env CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=<30~60> claude -p --input-format stream-json --output-format stream-json --verbose --safe-mode --strict-mcp-config --tools "" --system-prompt "$SYS" --model <MODEL_C> --effort <EFFORT_C> --autocompact 100k --no-session-persistence` 그리고 stdin에 조각마다 user 줄 1개, 마지막에 Q. 또는 조각 사이에 `/compact <지시>`를 user 줄로 보내는 방식(spike C5에서 동작 확인) | 발동 시점(창·퍼센트), compaction 직후의 일부 지시(수동 /compact의 지시문) | 요약문의 내용과 길이는 제품이 정한다(제품 고정 prompt). 자동 발동은 규모 S(D ≤ 64K)에서는 100k 창 × 퍼센트로 낮춰야 일어난다. 요약 길이 상한은 줄 수 없다 → 「요약 길이 고정」은 (가)만 가능 |
| rag | harness가 임베딩 검색(층 S와 같은 검색기)으로 상위 k개를 뽑아 prompt에 넣고 base와 같은 명령으로 한 번 호출 | 검색 결과 (같은 검색기, 같은 k) | 검색기는 제품 밖이다. 제품은 검색 결과만 본다. 임베딩 비용은 제품 한도가 아니라 harness 쪽 |
| agent | `cd $RUN; claude -p "$Q" --restricted --tools "Read,Glob,Grep,Write,Edit" --allowedTools "Read" "Glob" "Grep" "Edit(notes/**)" --disallowedTools "WebFetch" "WebSearch" "Bash" "Agent" "Edit(data/**)" --permission-mode dontAsk --model <MODEL_C> --effort <EFFORT_C> --safe-mode --strict-mcp-config --system-prompt "$SYS_AGENT" --json-schema "$SCHEMA" --max-turns <M> --no-session-persistence --output-format stream-json --verbose`. 작업 폴더에는 data/(D를 조각 파일로, 시간순 이름), notes/(빈 폴더)가 있다 | 도구 집합(init 이벤트의 tools로 증명), 폴더 밖 접근(`--restricted`), 쓰기 범위(notes/만), 웹 없음, step 상한(`--max-turns`) | Grep·Glob이 이름 지정으로 켜지는지, 도구를 켠 overhead, Bash 없이 충분한 검색이 되는지는 spike C2. `--restricted`는 hook·MCP를 flag로 주면 실행될 수 있으나 우리는 주지 않는다 |

정보를 「시간순으로」 주는 방법

| 방식 | 가능 여부 | 차이와 위험 |
|---|---|---|
| 한 세션에 turn을 이어 넣기 (stream-json 한 프로세스 또는 `--session-id`+`--resume`) | 가능 | 모델 context에 조각이 쌓인다 → 호출마다 입력이 커진다(token 합이 조각 수의 제곱에 비례, A5). 단 prompt cache로 대부분 cache read가 된다. 세션 안의 이전 turn은 모델이 보는 기억이다. 가장 「ctx-full을 시간순으로」에 가깝다 |
| 파일을 시간순으로 더하기 (data/에 d_001.txt, d_002.txt ...) | 가능(agent arm) | 투입 구간에 LLM 호출이 없다. 「투입 시간」이 0에 가깝고 과제 구간에 찾는 비용이 몰린다. 파일 이름의 시간순이 정보를 주므로(수정 사건의 앞뒤) 이름 규칙을 고정한다. 투입 구간을 일부러 두려면 조각마다 agent가 노트를 쓰게 하는 호출을 넣을 수 있다(`np0`·`agent` 정의의 「묶음당 2호출」과 맞춘다) |

답의 형식 고정과 실패 처리 (Claude)

| 상황 | 신호 | 처리 규칙 (제안) |
|---|---|---|
| 형식 오류 | result.subtype = error_max_structured_output_retries 또는 structured_output 필드 없음 | 호출 수에는 센다(num_turns·modelUsage에 이미 들어 있음). 같은 입력으로 최대 1회만 다시 호출하고 원인 「형식」으로 기록. 그래도 실패면 status=format_fail로 채점(오답과 구분) |
| 거부 | stop_reason = refusal 또는 assistant 메시지의 error | 재시도하지 않는다. 「거부」로 기록(채점에서 오답과 분리해 보고) |
| 시간 초과 | harness의 wall 상한(예: 호출당 600초, 근거 없음=제안; χ-Bench는 1800초 사용) 초과 | SIGINT로 끊고(SIGTERM은 turn을 기록하지 않는다, CC문서/headless) 「시간 초과」로 기록. 재시도 1회 |
| 한도 도달 | rate_limit_event.status = rejected, 또는 result 텍스트 `You've hit your session limit` / `weekly limit`, `errorCode: credits_required` | 즉시 batch를 멈춘다. 다른 계정·다른 모델·API 키로 넘어가지 않는다. resets_at까지 대기하고 같은 run_id로 재개한다. 재개할 수 없는 부분 결과는 run 단위로 버린다 |
| 서버 오류 | system/api_retry의 error_status, result.api_error_status | api_retry는 장부에 기록하되 run 실패로 세지 않는다. result가 error면 1회 재시도 |
| context 초과 | terminal_reason = prompt_too_long | 「불가」로 기록, 재시도 없음 |

### A2.2 Codex CLI 명령 틀

공통 환경(제안): `CODEX_HOME`을 run용 폴더로 분리하고 그 안에 최소 config.toml과 (인증 파일을 가리키는 링크)를 둔다. 인증 파일을 복사하거나 읽는 작업은 계획 작성자 또는 사용자가 한다(이 조사에서는 하지 않았다). 한 auth.json을 두 프로세스가 동시에 쓰지 않게 직렬로만 돌린다(공식: serialized job stream). 분리하지 않으려면 사용자의 Codex 세션 기록 폴더에 rollout이 쌓이고 사용자 전역 AGENTS.md가 읽힐 수 있다.

공통 플래그: `-m <MODEL_X> -c model_reasoning_effort="<EFFORT_X>" --ignore-user-config --ignore-rules --skip-git-repo-check -C $RUN --json --output-schema $SCHEMA.json -o $OUT/final.txt` + `-c web_search="disabled" --disable multi_agent --disable goals --disable apps -c service_tier=default(또는 키 생략)` + stdin을 닫는다(`< /dev/null`). `--ephemeral`은 쓰지 않는다(호출별 기록이 사라진다).

주의: `--ignore-user-config`를 쓰면 사용자 설정(model, effort 등)이 적용되지 않는다. 그러므로 model과 effort를 반드시 명시한다.

주의: 기본 지시·도구 정의가 입력 28,216 token을 차지한다(계획 작성자 실측). 줄이는 후보: `-c features.shell_tool=false`(agent arm 제외), `-c model_instructions_file=<짧은 파일>`(내장 지시 대체). 줄어드는 양은 spike X1에서 잰다.

| arm | 명령 틀 | 통제할 수 있는 것 | 통제 못 하는 것·메모 |
|---|---|---|---|
| base | `codex exec <공통> -s read-only -c features.shell_tool=false "$Q" < /dev/null` | 모델·effort·형식 | 28K 안팎의 내장 지시(줄이기 전). reasoning token은 숨겨진 출력으로 든다(output_tokens·reasoning_output_tokens로만 보인다) |
| ctx-full | prompt = D + Q를 stdin(`codex exec -`)으로 준다. 질문마다 호출 | 한 호출에 D 전체. 도구는 shell_tool=false로 제거 | 모델이 도구를 쓰려 하면 형식 오류가 난다 → shell_tool=false로 방지. 창 828,400(로컬 기록) |
| ctx-compact (가) | Claude와 같은 절차. 조각 묶음마다 `codex exec <공통> -c features.shell_tool=false`로 요약 갱신, `--output-schema`로 {"summary": string} | 요약 길이 상한(harness) | 호출마다 고정 overhead 28K(줄이기 전)가 든다. Claude보다 token이 훨씬 많이 든다(A5) |
| ctx-compact (나) 제품 자동 compaction | `-c model_auto_compact_token_limit=<예: 40000>` `-c model_auto_compact_token_limit_scope="body_after_prefix"`로 한 thread에 turn을 이어 넣는다(`codex exec` → `codex exec resume <thread_id> "<다음 조각>"` 반복, 또는 SDK의 `thread.run()` 반복). 필요하면 `-c compact_prompt="<고정 지시>"`로 요약 지시를 고정 | 발동 임계, 요약 지시문(compact_prompt) | 요약 길이 상한을 줄 수는 없다(지시문에 쓰는 것뿐). resume은 turn마다 새 프로세스(시작 비용)다. `codex exec`에서 compaction이 실제로 발동하는지는 spike X4 |
| rag | harness 검색 결과 + Q를 한 번 호출(base와 같은 명령) | 같음 | 같음 |
| agent | `codex exec <공통, shell_tool 켬> -s workspace-write -c default_permissions="fcl-agent" -c 'permissions.fcl-agent.extends=":read-only"' ...` 그리고 config의 권한 프로필로 파일 시스템을 `:minimal` read + `:workspace_roots`(data/ read, notes/ write)로 한정. 네트워크는 workspace-write 기본이 꺼짐, `web_search="disabled"`. 작업 폴더는 data/(D 조각 파일), notes/. 위 `-c` 두 줄의 정확한 TOML 형태는 CODEX_HOME의 config.toml에 `[permissions.fcl-agent]`를 정의하는 방식이 되며 spike X2에서 확정한다(문서의 예시는 파일 형식이다) | 도구 호출 trace(item: command_execution, file_change), 폴더 밖 접근 시도(sandbox 거부), step 수는 command_execution 수로 센다 | 권한 프로필은 beta다. shell 도구이므로 agent가 임의 명령(rg, python)을 쓴다 — Claude의 도구 한정보다 넓다(「agent의 능력」이 제품마다 다르다는 뜻이니 보고에 적는다). step 상한을 거는 flag가 없다 → harness의 wall·token 상한으로 끊는다(문서에서 max-turns에 해당하는 옵션을 찾지 못했다) |

시간순 투입: Claude와 같다. (한 thread에 turn 이어넣기 = `exec resume` 또는 SDK, 파일을 시간순으로 더하기 = agent arm). `exec resume`은 turn마다 turn.completed.usage가 thread 누적이므로 차이를 구한다.

답의 형식 고정과 실패 처리 (Codex)

| 상황 | 신호 | 처리 규칙 (제안) |
|---|---|---|
| 형식 오류 | final 메시지가 schema에 안 맞음(harness가 검증) | 1회 재호출, 그래도 실패면 format_fail |
| 거부·정책 | turn.failed 또는 error item, `model rerouted` item | 재시도 없이 기록. rerouted는 모델이 바뀐 것이므로 그 run을 INVALID로 표시하고 원인을 보고 |
| 시간 초과 | harness wall 상한 | SIGINT, 「시간 초과」 기록, 1회 재시도 |
| 한도 도달 | rollout의 rate_limits.rate_limit_reached_type, spend_control_reached, 또는 turn.failed 메시지 | 즉시 멈춤. 모델·계정을 바꾸지 않는다. resets_at까지 대기 |
| context 초과 | turn.failed에 context 관련 메시지(문구는 문서에 없음) | 「불가」 기록 |

### A2.3 Antigravity (agy) — 사람이 직접 소수 run만. 이 조사에서는 실행하지 않았다.

| arm | 가능 여부 | 메모 |
|---|---|---|
| base, ctx-full, rag | 가능(`agy -p "..." --output-format json --json-schema "$SCHEMA" --model <슬러그> --effort <e>`) | 도구를 끄는 플래그가 `--help`에 없다. `--settings`로 가능한지는 문서에서 찾지 못했다. 그래서 「도구 없음」 통제가 약하다 → 결과 등급 상한 필요 |
| ctx-compact | (가)만 가능(stateless 호출). (나)는 compaction 기록·통제 수단을 문서에서 찾지 못했다 | |
| agent | 가능(기본 agent loop). `--sandbox`, `--mode`로 일부 제한 | 폴더 밖 접근·웹 도구 차단 방법은 찾지 못했다 |
| 측정 | json 봉투의 usage·duration_seconds·num_turns. stream-json의 step_update.usage | 호출별 context 길이는 step_update에 있으나 의미는 문서에 정의가 없다 |
| 운영 | 약관상 headless는 허용(A1.3). 그래도 한도는 모델별 quota이며 수치 비공개, 초과분은 AI credit 과금 가능. 「AI Credit Overages」가 Never로 돼 있는지 사람이 먼저 확인한다 | 호스트 방침: 무인 자동 호출 금지. 이 문서의 제안: 사람이 직접 하는 수 run(예: 규모 S의 한 world, arm 3개)만 |

## A3. 다섯 값의 추출 대응표

| 값 | Claude Code | Codex CLI | Antigravity |
|---|---|---|---|
| LLM 호출 수 | stream-json에서 main loop(parent_tool_use_id = null)의 assistant 메시지를 message.id 기준으로 중복 제거해 센다. 하위 agent 호출은 agent_id가 있는 것을 따로 센다. 숨은 호출(compaction 등)은 이벤트로 안 보이므로 `result.modelUsage` 합계 token − per-step 합계 token 차이로 존재를 탐지한다(차이 > 0이면 숨은 호출 있음). 구조화 출력 재시도와 api_retry는 별도 열로 센다 | 호출별 기록을 쓸 때: rollout의 `token_usage_record`(response_id 고유)를 센다. exec JSON만 쓸 때는 못 센다(turn.completed는 thread 누적). compaction 요청이 token_usage_record로 남는지는 미확인 → spike X4 | json 봉투의 num_turns(의미 정의 없음). stream-json의 step_type=agent_response 개수 |
| 호출마다 context 길이 | assistant 메시지마다 input_tokens + cache_creation_input_tokens + cache_read_input_tokens (셋을 더해야 한다. 계획 작성자 실측에서 input_tokens는 2뿐이었다). 출력은 따로. 단 output_tokens placeholder 문제(A1.1) → 출력은 result에서 | token_usage_record.usage.input_tokens(cached 포함으로 보임) 또는 token_count.info.last_token_usage.input_tokens. 서버 쪽 창은 info.model_context_window | step_update.usage(정의 없음) |
| e2e 시간 | harness의 단조 시계로 프로세스 시작\~종료(wall)를 잰다. 구간 분리: 투입 구간 = 첫 조각 전달\~마지막 조각 turn의 result 수신, 과제 구간 = Q 전달\~마지막 result. 보조: result.duration_ms(turn), duration_api_ms, ttft_ms. 프로세스 시작 비용은 따로 잰다(빈 호출 1회의 wall) | harness wall + exec의 item 이벤트 도착 시각(harness가 수신 시각을 기록). rollout의 task_started·task_complete 이벤트 시각 | json 봉투의 duration_seconds(streaming 입력에서는 누적) + harness wall |
| 총 사용 token | result.modelUsage의 모델별 inputTokens + cacheReadInputTokens + cacheCreationInputTokens + outputTokens(내부 호출 포함). streaming-input에서는 modelUsage가 누적이므로 이웃 result의 차이로 구간 값을 만든다. `--resume` 호출은 세션 누적이므로 이웃 호출의 차이로 구한다 | 마지막 turn.completed.usage(thread 누적)에서 시작 시 값을 뺀다. 입력 token = input_tokens(cached 포함), 출력 = output_tokens(reasoning 포함 여부는 `last_usage_includes_reasoning` 필드가 알려 준다) | json 봉투 usage.total_tokens(정의 불명) |
| 과제 달성 | 제품 밖. result.structured_output(또는 result 텍스트)을 evaluator가 채점 | final 메시지(`-o` 파일 또는 마지막 agent_message)를 evaluator가 채점 | response/structured_output을 채점 |

캐시·thinking·고정 overhead의 처리 (제안)

- 원칙: 원장에는 token을 다섯 칸으로 따로 적는다: 입력(비캐시), cache read, cache write(생성), 출력, (출력 중) thinking·reasoning. 하나로 합친 값만 적지 않는다. 논문의 「총 사용 token」은 입력 + 출력의 논리 token(cache read 포함, 5.1의 정의와 같다)으로 보고하고, 비캐시 입력과 cache read를 괄호로 병기한다.
- 고정 overhead o: 같은 모델·같은 설정으로 「빈 prompt에 가까운 호출」을 반복 측정해 run 시작 전에 기록한다(Claude: 계획 작성자 실측 약 751 token = 2 + 749, 도구 없음·짧은 system prompt. Codex: 입력 28,216 중 cached 13,952). 보고서에 두 줄로 적는다: (1) 원값, (2) 보정값 = 원값 − o × 호출 수. 보정값은 「D와 과제가 만든 token」이며 제품끼리의 비교에는 보정값을 쓰되 원값도 같은 표에 둔다. 보정 대상은 호출마다 반복되는 접두(system prompt + 도구 정의)이며, agent arm에서는 도구 호출이 만든 token은 보정하지 않는다(그것이 arm의 비용이다).
- cache: 같은 접두가 반복되면 대부분 cache read가 된다(어림으로 99% 안팎). 구독에서는 이것이 한도에 어떻게 가중되는지 비공개다. 그래서 「논리 token」과 「비캐시 token」을 둘 다 적고 한도 소비는 별도 실측(A5)으로 잰다.
- thinking·reasoning: Claude는 output_tokens에 포함, Codex는 output_tokens·reasoning_output_tokens로 분리 보고(포함 관계는 last_usage_includes_reasoning 필드로 확인). effort를 고정해도 token 수는 비결정적이다 → 반복 run으로 분포를 보고한다.

잴 수 없는 것

| 항목 | 이유 | 보고 방법 |
|---|---|---|
| 서버 쪽 재시도·내부 라우팅 | Claude: api_retry 이벤트로 일부 보이나 서버 안의 재시도는 안 보인다. Codex: 서버 쪽은 보이지 않는다 | 「관측된 재시도 수」와 「관측 불가」를 구분해 적는다 |
| 숨은 호출 | Claude의 compaction·제목 등 내부 호출은 이벤트로 안 보이고 modelUsage에만 합쳐진다. Codex는 memories(기본 꺼짐)·compaction 요청이 token_usage_record로 남는지 미확인 | 합계 − 가시 호출 합계의 차이를 「숨은 token」으로 보고 |
| 서버의 실제 모델 | 요청한 모델 ID와 서버가 쓴 모델이 다를 수 있다(안전 fallback, rerouting) | Claude는 assistant.message.model과 modelUsage의 키, Codex는 turn_context.model·`model rerouted` item을 run마다 기록 |
| 구독 한도의 가중 | 비공개 | A5의 실측 |
| 호출 시점의 서버 부하 | 시간(e2e) 변동 | 반복·시각 기록, 같은 시간대 교차 실행 |

## A4. 환경 통제 점검표

| 항목 | Claude Code | Codex CLI | 확인 방법 |
|---|---|---|---|
| 사용자 설정·memory·hook·MCP·skill 차단 | `--safe-mode --strict-mcp-config --disable-slash-commands`. 관리형 설정이 있으면 남는다(`/status`로 확인). `--bare`는 구독 불가 | `--ignore-user-config --ignore-rules`, CODEX_HOME 분리, `features.memories`는 기본 꺼짐, `skills.include_instructions=false`, hook은 `features.hooks=false` | Claude: stream-json init의 tools·mcp_servers·plugins 비어 있음. Codex: `codex debug prompt-input`(로컬 출력일 가능성, spike), rollout의 session_meta·turn_context |
| 지시 파일(CLAUDE.md, AGENTS.md) | 빈 작업 폴더(상위에 파일 없음), safe-mode가 CLAUDE.md를 끈다. 임시 폴더 아래에 둔다 | 빈 작업 폴더(git 루트 없음), `project_doc_max_bytes=0`(효과는 spike), 전역 AGENTS.md는 CODEX_HOME 분리로 차단 | 첫 요청의 입력 token이 빈 호출 기준(o)과 같은가 |
| 작업 디렉터리 격리 | run마다 임시 폴더 아래 새 폴더 `<run_id>/work`, 이전 run의 파일 없음. data는 읽기 전용 복사 | 같음 + 권한 프로필(beta)로 읽기 범위 한정 | agent arm에서 폴더 밖 읽기 시도를 일부러 지시해 거부 확인(spike) |
| 모델 ID·effort 고정 | `--model <전체 ID>`(별칭 금지), `--effort`, 응답마다 assistant.message.model 기록. `--fallback-model` 주지 않음, `switchModelsOnFlag:false` | `-m <ID>` + `-c model_reasoning_effort`, `service_tier` 명시, rollout turn_context.model 기록, `model rerouted` 감지 | 모든 run의 응답 모델 = 요청 모델인지 장부에서 대조 |
| 버전 기록 | `claude --version`, init 이벤트의 claude_code_version, `DISABLE_AUTOUPDATER=1`. 실험 중에는 업데이트하지 않는다 | `codex --version`, 설치 경로 hash, 자동 업데이트 확인(`check_for_update_on_startup=false`), 실험 중 업데이트 금지 | 실험 시작·종료 시 두 번 기록, 달라지면 그 구간의 결과를 INVALID |
| 날짜·시각 기록 | run마다 시작·종료 UTC, 서버 모델 갱신은 알 수 없으므로 날짜가 유일한 단서 | 같음 | 장부 |
| 동시 실행 금지 | 직렬 실행. 한 구독의 한도와 서버 부하·cache를 공유하므로 병렬은 시간·한도 측정을 오염시킨다. 사용자의 다른 세션이 같은 구독을 쓰는 점은 통제 불가 | 직렬(공식도 「serialized job stream」) | 장부의 시작·종료 시각이 겹치지 않는지 |
| 실행 순서 무작위화 | arm × 규모 × world × 반복의 순서를 seed로 섞고(seed는 장부에 기록), 같은 world·같은 Q 순서를 모든 arm이 쓴다. 시간대 효과를 줄이려 arm을 교차(interleave)한다 | 같음 | 순서 파일 hash |
| 재시도 규칙 | 형식 오류 1회, 서버 오류 1회, 시간 초과 1회. 재시도는 원장에 별도 호출로 남는다. 성공한 재시도도 「재시도 있음」 표시 | 같음 | 원장 |
| 한도 도달 때 | 즉시 중단. 다른 계정·모델·API 키로 넘어가지 않는다. resets_at까지 대기(사람이 정한 시각에 재개), 재개 때 실행 순서 파일에서 이어간다 | 같음 | 중단·재개 시각을 장부에 |
| API 키 혼입 방지 | 환경에서 ANTHROPIC_API_KEY 등 제거(`env -u`). 인증 방식은 init 또는 `/status`로 확인(구독 로그인인지) | `CODEX_API_KEY`·`OPENAI_API_KEY` 제거. 인증 모드는 CODEX_HOME의 auth_mode가 chatgpt인지(파일 내용을 읽지 말고 `codex login status`를 쓴다 — 명령 존재는 `codex login --help`로 확인했고 실행은 하지 않았다) | 장부에 「구독 인증」 표시 |
| 원시 출력 보존·hash | stdout(JSON/stream-json), stderr, 종료 코드, prompt 파일, schema, 환경 변수 목록(값 제외 이름)을 run 폴더에 저장하고 sha256을 장부에 | 위 + rollout 파일 사본(호출별 기록)과 sha256 | 장부 |
| 비밀·개인정보 | 장부·산출물에 대화 본문이 아닌 hash만. 합성 세계라서 D·Q에는 개인정보가 없다 | 같음 | 사전 검사 |
| 추가 통신·부작용 차단 | `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`(자동 업데이트·telemetry 등, 효과 spike). `CLAUDE_CODE_DISABLE_FEATURE_FLAGS=1`은 서버 flag에 따른 동작 변동을 줄이나 「제품 그대로」에서 멀어진다 → 선택 사항으로 두고 계획 작성자가 정한다 | `features.multi_agent`, `features.goals`, `features.apps` 끔, `analytics.enabled=false` | init·rollout |

닫힌 제품이라 통제할 수 없는 것

| 항목 | 영향 | 보고 방법 |
|---|---|---|
| 서버 쪽 모델 갱신(같은 ID의 가중치·시스템 prompt·flag 변경) | 시간에 따라 결과가 변한다 | 실험 기간을 짧게(가능하면 며칠 안), 날짜와 버전 기록, 시작·끝에 같은 canary 질문 세트를 돌려 변화 감시 |
| 서버 부하·지연 | e2e 시간 변동 | 반복, 시각 기록, P50·P95 병기. 층 S와 층 R의 시간을 같은 곡선에 올리지 않는다 |
| 샘플링 비결정성 | 같은 입력에서 답·token 수가 다르다. temperature를 고정하는 flag가 두 제품 모두 없다(Codex는 sampling 키를 못 찾았다) | 같은 run을 반복(n회)해 분포를 보고, 「greedy」라고 쓰지 않는다 |
| 내부 지시·도구 정의 | 제품 고정 overhead가 크고 버전마다 바뀐다(Codex 28K, Claude 도구 켜면 증가) | 빈 호출 기준 overhead를 run마다 측정 |
| 숨은 호출·재시도·모델 rerouting | token·시간·모델이 변한다 | A3의 탐지 규칙, 모델 불일치 run은 INVALID 표시 |
| 사용자의 다른 작업이 같은 한도를 쓴다 | 한도 도달 시점이 예측 불가, 서버 부하 | 하루 상한(A5.4), 한도 상태를 매 batch 앞에 기록 |
| 약관·정책 변경 | 이용 가능 여부 | 날짜와 문서 URL을 보고서에 |

## A5. 한도 예산 모형

### A5.1 run 하나가 쓰는 token (식)

변수: n = D의 token 수, k = 조각 수(조각당 p = n/k), q = 질문 수, o = 호출마다 붙는 고정 overhead, t = 질문 token, a = 답 token, S = 요약 상한, c = compaction 묶음 크기, r = 검색 결과 token, L = agent의 호출당 step 수, ρ = agent가 읽는 D의 비율, w = step마다 쌓이는 token(도구 호출·판단), m = ceil(n/c).

입력은 「논리 입력」(cache read 포함)이다.

| arm | 논리 입력 I | 출력 O | 비고 |
|---|---|---|---|
| base | q(o + t) | q·a | |
| ctx-full (질문마다 호출) | q(o + n + t) | q·a | 첫 호출만 비캐시, 이후 cache read가 대부분 |
| ctx-compact (가) | m(o + S + min(c,n)) + q(o + S + t) | m·S + q·a | 요약 호출 m회가 투입 구간 |
| ctx-compact (나) 제품 compaction | 투입: k·o + p·k(k+1)/2 (turn이 쌓이는 제곱항) + compaction 호출마다 약 (compaction 시점 context). 과제: q(o + 요약 + t) | k·(ack) + (compaction 요약 출력) + q·a | 조각을 작게(p 작게) 줄수록 k²에 비례해 커진다. 조각 크기는 4K 이상 권장 |
| 한 세션에 turn 이어넣기, compaction 없음 (ctx-full의 시간순판) | k·o + p·k(k+1)/2 + q(o + n + t) (과제 turn이 쌓이는 기록 위에서 도는 것은 위 값의 상한) | k·(ack) + q·a | |
| rag | q(o + r + t) | q·a | |
| agent (파일, 질문마다 새 프로세스) | q · [L(o + t) + w·L(L−1)/2 + ρ·n·(L−1)/2] | q·L·(step 출력) | step마다 context가 자란다. o에는 도구 정의가 들어 있다 |

단위 변환: Claude o_plain ≈ 750(계획 작성자 실측), o_agent는 미측정(아래 계산은 15,000을 넣은 어림이며 근거는 없다 → spike C2에서 교체). Codex o ≈ 28,200(계획 작성자 실측).

### A5.2 규모별 어림

(q=20, t=300, a=150, S=2,000, c=4,000, r=3,000, L=8, ρ=0.3, w=300, p=1,000. 계산: 계산 스크립트, 어림)

Claude Code (o_plain=750, o_agent=15,000[가정])

| n | base | ctx-full | compact(가) | rag | agent | 한 세션 이어넣기(p=1K) |
|---|---|---|---|---|---|---|
| 2K | 21K | 61K | 66K | 81K | 2.66M | 66K |
| 8K | 21K | 181K | 74K | 81K | 2.78M | 223K |
| 32K | 21K | 661K | 115K | 81K | 3.29M | 1.21M |
| 64K | 21K | 1.30M | 169K | 81K | 3.96M | 3.43M |
| 100K | 21K | 2.02M | 230K | 81K | 4.72M | 7.15M |
| 400K | 21K | 8.02M | 736K | 81K | 11.02M | 88.5M (p=1K; p=20K로 키우면 약 4.2M으로 줄어든다, 어림) |

Codex CLI (o=28,200, 줄이기 전)

| n | base | ctx-full | compact(가) | rag | agent | 한 세션 이어넣기(p=1K) |
|---|---|---|---|---|---|---|
| 2K | 570K | 610K | 642K | 630K | 4.77M | 669K |
| 8K | 570K | 730K | 678K | 630K | 4.90M | 992K |
| 32K | 570K | 1.21M | 884K | 630K | 5.40M | 2.64M |
| 64K | 570K | 1.85M | 1.16M | 630K | 6.07M | 5.73M |
| 100K | 570K | 2.57M | 1.47M | 630K | 6.83M | 10.4M |
| 400K | 570K | 8.57M | 4.03M | 630K | 13.1M | 100M |

읽는 법: 숫자는 한 world·한 arm·한 반복의 논리 입력 token(질문 20개)이다. 출력은 arm마다 대개 3K\~80K다. 이 입력의 99% 안팎이 cache read일 것으로 보인다(어림). Codex는 o가 커서 base조차 570K다. 규모 S에서는 D의 token 수보다 overhead가 훨씬 크다 → 이 점이 층 R의 핵심 한계다.

한 세션 이어넣기(p=1K)는 규모 L에서 폭발한다(제곱항). 계획 문서는 조각 크기를 4K~20K로 키우거나 규모 L에서 이 arm을 빼는 것을 고려해야 한다(제안).

### A5.3 구독 한도 안에서 며칠에 몇 run인가 (추정 방법)

- 한도 소비는 token 수에 선형이 아니고 가중(모델, cache 여부, 출력)이 비공개다. 그래서 「token → %」 변환표를 spike에서 만든다(제안).
- Codex: 호출 전후의 `rate_limits.primary.used_percent`(rollout의 token_count)의 차를 쓴다. used_percent는 정수(1% 단위)라서 run 하나(예상 1% 미만)로는 분해능이 모자란다 → 같은 설정의 run을 10~20개 묶어 Δ를 재고 나눈다(제안). 이 호스트에서 사용자의 다른 세션이 같은 한도를 쓰므로 측정 중에는 다른 Codex 작업을 쉬게 한다.
- 참고: 로컬 기록의 사용률 변화로 환산 계수를 어림할 수는 있다. 다만 같은 시간에 다른 세션이 쓴 한도가 섞여 과대하게 나오고, 값이 계정의 플랜에 달려 있어 이 기록에 적지 않는다. spike 값으로 정하고 하루에 돌릴 수 있는 run 수도 그 값으로 계산한다.
- Claude: (a) `rate_limit_event`의 utilization·status를 매 run 기록하고, (b) 한 batch의 앞뒤에 `/usage`를 prompt로 보내 usage_report.rate_limits.limits[].percent(session·weekly 행)의 차를 낸다. (c) 분해능이 정수 %인지 소수인지는 문서에 명시 없음 → spike C10. Claude는 5시간 창이 있어 한 batch가 한 창을 넘기지 않게 크기를 정한다.
- 변환식(제안): runs/day = floor(DAILY_CAP_pp / pp_per_run). DAILY_CAP_pp는 A5.4.

### A5.4 하루 상한 규칙

(제안; 숫자는 근거가 아니라 사용자의 다른 작업을 보호하려는 임의값이며 계획 작성자가 바꿀 수 있다)

| 규칙 | 내용 |
|---|---|
| R1 시작 전 점검 | batch를 시작하기 전에 두 제품의 주간·5시간 사용률을 읽어 장부에 적는다. 주간 사용률이 60% 이상이면 그날 실험을 시작하지 않는다 |
| R2 하루 몫 | 그날 실험이 쓰는 한도는 주간 한도의 10pp 이하(제품별). 넘기기 직전에 batch를 멈추고 남은 run은 다음 날로 미룬다 |
| R3 중단선 | 실험 중 주간 사용률이 80%에 닿거나 5시간 창 사용률이 70%에 닿으면 즉시 멈추고 계획 작성자에게 보고한다 |
| R4 우회 금지 | 한도에 닿아도 다른 계정·모델·API 키·다른 제품으로 넘어가지 않는다. 기다렸다가 같은 run_id로 재개한다 |
| R5 시간대 | 사용자가 평소 작업하는 시간대를 피해 배치한다(시간대는 계획 작성자가 정한다) |
| R6 단위 | 한 batch = 같은 제품·같은 arm 묶음. 무작위 순서는 batch 안에서 섞는다 |

## A6. 타당성 위협

### A6.1 제품 agent를 대조군으로 쓴 공개 평가의 선례 (모두 논문 본문 일부를 읽었다)

| 선례 | 무엇을 고정했나 | 우리에게 주는 것 |
|---|---|---|
| S173 LongMemEval-V2 (Wu et al., arXiv 2605.12493) — 부록 C.1, C.3, E.2 | Codex v0.117.0 바이너리를 GitHub release에서 받아 모든 실험에 같은 것을 썼다. 모델 GPT-5.4-mini, reasoning xhigh. 격리된 sandbox에 trajectory를 파일로 두고 `codex exec`를 python harness가 호출. 지시문은 초기에 손으로 조정해 「제품 능력을 과소평가하지 않게」 했다. 비교 대상은 같은 reader(Qwen3.5-9B)를 쓰는 RAG 방식. Codex 정확도 69.9%(Small)/68.7%(Medium), 지연 177~186초/질문(Table 2). **윤리 부분(E.2): 「OpenAI API 접근을 썼고 ChatGPT 구독은 쓰지 않았다. 소비자 제품 이용약관 위반을 피하려고」** | 우리와 가장 닮은 선례다(파일 + 제품 agent vs RAG). 구독 사용 위험을 이미 한 번 문제 삼았다. 지시문을 손으로 조정한 사실을 보고했다 → 우리도 「arm마다 같은 dev 조정 횟수」를 적는다 |
| S210 Coding Agents are Effective Long-Context Processors (Cao et al., arXiv 2603.20432) — §3.3, Table 1, Table 5 | Codex v0.46.0 + GPT-5, 기본 system prompt, 파일 시스템에 문서를 두고 경로만 준다. Claude Code + Sonnet 4.5는 예산 때문에 두 benchmark에만. 질문 200개를 표본으로 하고 모든 baseline을 같은 표본에서 다시 돌렸다. 비교: GPT-5 full context(창 슬라이딩), RAG, ReAct agent, RLM. 질문당 비용(USD, API 환산)을 보고 | arm a(전부), c(agent)가 비슷하다. 「전부 쓰기」 baseline을 창 슬라이딩으로 만든 점, 비용을 질문당 값으로 보고한 점을 참고. 단 비용은 API 환산이며 구독 한도가 아니다 |
| S211 χ-Bench (Chen et al., arXiv 2605.16679v4) — §4.1, 부록 E.3, E.5 Table 12 | Claude Code 2.1.123, Codex 0.128.0, Gemini CLI 0.40.0을 표로 고정. 과제당 3회 반복, pass@1·pass@3·pass^3 보고. agent wall-clock 1800초(사전 실험 P99의 약 2배), 컨테이너 자원 고정(2 CPU, 4GB), 「sampling은 일부러 덮어쓰지 않았다」, 제품의 compaction은 harness 기본값, 시도당 비용(USD) 보고. 제품 기본 compaction이 Codex에서 PA 한 세션에 4~6회 발동, Claude(1M)는 발동 안 함을 보고 | 반복 실행과 신뢰구간(과제 단위 bootstrap), 버전 표, 시간 상한의 근거 서술을 따라 한다. compaction이 제품마다 달리 발동한다는 점이 우리 arm (나)의 경고다 |
| S212 Benchmarks as Software (Buchanan et al., arXiv 2611.08417) — §6.2, Fig. 6, 부록 B.3 | harness(Codex vs Terminus-2)를 같은 모델로 바꾸면 정확도가 약 20pp 움직이나(GPT-5.4) 시간 상한을 32배로 늘리면 격차 대부분이 사라진다. 자원(시간·출력 token) 상한이 측정 명세의 일부라고 주장. effort(high/xhigh)를 harness별로 명시 | 시간 상한과 token 상한을 사전 지정해 보고하고, 상한을 바꾼 민감도 점검을 하라는 근거. 우리의 「예산 상한 벡터」(18-poc §4.2)와 일치 |
| S213 Terminal-Bench (Merrill et al., arXiv 2601.11868) | Harbor harness, Claude Code·Codex CLI 등 지원(2차 출처 요약만 확인, 논문 본문은 읽지 못했다) | 인용만 하고 수치는 쓰지 않는다 |

### A6.2 재현성 관행 (선례에서 공통으로 보인 것)

- 제품 버전을 표로 적는다(S211 Table 12, S173 부록). 모델 ID·effort를 적는다(S212 Table 6).
- 반복 실행(과제당 3회, S211)과 분포 보고. 시간·token 상한을 보고(S212).
- 제품의 기본 지시문·compaction을 건드렸는지, 손으로 조정했는지를 적는다(S173).
- 제안: 시작·끝에 canary 세트를 돌려 서버 쪽 변화를 감시한다. 날짜를 적는다.

### A6.3 「같은 기반이 아니다」를 문구로 다루는 제안

- 층 R의 결과 등급 상한: 「참고선(reference line)」이라 부른다. 「Transformer 방식 대조군의 결과」로 부르지 않는다. 층 S의 같은 기반 비교만 「통제 비교」다.
- 보고서 표 머리와 그림 범례에 제품·버전·모델 ID·날짜를 항상 적고, 「서로 다른 모델 크기·학습·내장 지시를 가진 제품」이라는 한 문장을 같은 쪽에 둔다.
- 금지 문구(제안): 「Melete가 Claude Code/Codex보다 낫다」「같은 조건에서」「공정한 비교」. 허용 문구: 「제품 agent가 같은 D와 Q에서 낸 값(참고)」「호출 수·token·시간의 규모 비교」.
- 절대 비교하지 않는 것: 층 R과 층 S의 e2e 시간(장치·서버가 다르다). 층 R의 token 수와 층 S의 token 수(tokenizer가 다르다)는 「논리 token」으로 병기하되 곡선을 겹치지 않는다.
- 제품 고정 overhead(Codex 28K 등)는 「제품 내장 지시·도구」로 따로 표기해 D의 비용과 섞지 않는다.
- 구독 사용의 정책 위험: 보고서에 「구독 로그인으로 unmodified 바이너리를 사용자 본인이 실행했다」고 적는다. Anthropic은 「ordinary, individual usage」를 가정한 한도라고 쓰므로, 대량 자동 실행 대신 소량·직렬·한도 보호 규칙(A5.4)을 둔다. 선례(S173)는 API를 썼다. → 사용자가 정한다.

## A7. P0 첫 spike에서 실제로 호출해 확인할 것 (모델 호출 17회, 한도 소비만 있고 금전 비용 없음)

원칙: 이 문서를 쓰는 동안은 하나도 호출하지 않았다. 아래는 계획 작성자가 승인한 뒤 직렬로 돌린다. 모든 호출은 짧은 합성 입력을 쓰고, 원시 출력을 보존한다. 「프로세스 1개 = 호출 1회」로 센다(한 프로세스 안의 여러 turn은 1회로 센다).

| # | 제품 | 호출 | 확인할 것 | 합격 기준 |
|---|---|---|---|---|
| C1 | Claude | haiku 고정, `--tools ""`, 짧은 system prompt, `--json-schema` 사용, json 출력 | 구조화 출력이 입력 token(overhead)과 num_turns를 얼마나 늘리나. `--settings`가 `--safe-mode`와 함께 적용되나(init 이벤트) | 입력 token이 계획 작성자 실측(751)과 비교 가능 |
| C2 | Claude | `--restricted --tools "Read,Glob,Grep,Write,Edit"` + 작업 폴더에 파일 3개, stream-json | 도구를 켠 고정 overhead, init.tools 목록, Grep·Glob이 이름 지정으로 켜지나, WebSearch 부재, 폴더 밖 읽기 지시 시 거부, 호출별 usage | init.tools = 지정한 5개, 폴더 밖 읽기 실패 |
| C3 | Claude | 위 C1에서 `--system-prompt`만 빼서 기본 지시를 쓴다 | 기본 system prompt의 token 크기(차이 = 기본 지시) | 차이를 숫자로 기록 |
| C4 | Claude | stream-json 입력으로 3 turn(조각 2 + 질문 1) 한 프로세스 | turn별 result.usage 범위(turn별 vs 누적), modelUsage 누적 규칙, cache_read의 증가, usage.cache_creation의 1h/5m 구분, rate_limit_event 유무, 세션 안의 `/usage`를 prompt로 보냈을 때 usage_report가 오고 모델 호출이 없는지(local_command) | 문서의 서술(turn별 usage, 누적 modelUsage)과 일치 |
| C5 | Claude | C4와 같은 프로세스 설정에서 turn 사이에 `/compact 지시`를 user 줄로 보낸다 | print/stream-json에서 수동 compaction 가능 여부, compact_boundary 이벤트, 숨은 호출 token(modelUsage 차이) | 동작하면 「compaction 시점 통제」가 가능 |
| C6 | Claude | `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=30 --autocompact 100k`, 약 40K token을 조각 4K씩 turn으로 넣는다(합성 텍스트) | 자동 compaction이 규모 S에서 발동하나(compact_boundary: trigger auto, pre_tokens), 발동 뒤 요약 길이(postTokens), turn별 usage의 변화 | 발동 + pre_tokens 기록 |
| C7 | Claude | (분석, 추가 호출 없음) C4 stream의 assistant per-step output_tokens 합 vs result.usage.output_tokens | 「per-step output_tokens는 placeholder」가 맞나, 로컬 transcript의 output_tokens는 최종값인가 | 차이를 숫자로 |
| C8 | Claude | C1과 같은 호출을 3회 반복 | 같은 입력의 답·output_tokens·duration 변동, ttft, cache 적중(2번째부터) | 변동 폭 기록 |
| C9 | Claude | (분석) C4·C8 앞뒤의 `rate_limit_event` | utilization·status의 분해능 | 정수/소수 확인 |
| X1 | Codex | 같은 짧은 prompt를 (a) 기본 (b) `--disable multi_agent --disable goals --disable apps -c web_search="disabled" -c features.shell_tool=false` (c) b + `-c model_instructions_file=<짧은 파일>` — 3회, `--ephemeral` 없이 | 고정 overhead(28K)가 줄어드는 양. rollout token_usage_record의 input 차이. 지시 파일 대체가 동작하나 | (c)의 입력이 (a)보다 작은가, 얼마나 |
| X2 | Codex | agent: 권한 프로필(`:minimal` read + 작업 폴더) + 파일 3개 + 질문 1개. 두 번째 호출은 폴더 밖 파일을 읽으라고 지시 | item 종류·command_execution 수, 폴더 밖 읽기 거부, 네트워크 차단, web_search 없음 | 폴더 밖 읽기가 sandbox에서 실패 |
| X3 | Codex | `codex exec`로 1회 + `codex exec resume <id>`로 1회(2 turn) | turn.completed.usage가 thread 누적인지(소스 확인과 일치), turn별 차이, rollout의 token_usage_record 개수 = 호출 수 | 누적임을 확인 |
| X4 | Codex | `-c model_auto_compact_token_limit=40000 -c model_auto_compact_token_limit_scope="body_after_prefix"`로 약 60K token 입력(합성) | exec에서 compaction이 발동하나, `compacted` 기록, compaction 요청이 token_usage_record로 남나, 그 token이 turn.completed 누적에 들어가나 | 발동 + 기록 |
| X5 | Codex | (분석) X1~X4 앞뒤의 rate_limits.primary.used_percent | 1% 분해능에서 호출 몇 개를 묶어야 Δ가 보이나 | 필요한 묶음 크기 산출 |
| 0호출 | Codex | (선택, 모델 호출이 아닌지 확인 후) `codex debug prompt-input`, `codex debug models --bundled` | 내장 지시·세션 context가 몇 token인가, 모델별 창·기본 effort | 로컬 출력만이면 overhead 측정에 쓴다 |

합계: C1~C6, C8(3회) = 9, X1(3) + X2(2) + X3(2) + X4(1) = 8 → 17회. 분석 항목(C7, C9, X5)은 추가 호출이 없다. 한도 소비는 대부분 작다(prompt가 짧다).

spike가 끝나면 이 문서의 「미확인」과 어림(Claude o_agent, Codex overhead 감축량, compaction 통제, 한도 환산표)을 실측으로 교체한다.

## B. 새 참고문헌

| 번호 | 제목 | 저자·날짜 | URL | 코드 URL | 확인 수준 | 한 줄 요약 |
|---|---|---|---|---|---|---|
| S210 | Coding Agents are Effective Long-Context Processors | Cao, Yin, Dhingra, Zhou, 2026-03-20 (arXiv v1) | https://arxiv.org/abs/2603.20432 | 논문에 「Our code is available at this repository」라고만 있고 URL은 확인하지 못했다 | 본문 일부(§2, §3.3, Table 1·5, 부록 A) | 문서를 파일로 두고 Codex·Claude Code가 찾아 답하게 하면 full-context·RAG·ReAct보다 높았다(Table 1) |
| S173 | LongMemEval-V2: Evaluating Long-Term Agent Memory Toward Experienced Colleagues | Wu, Ji, Kawatkar, Kwan, Gu, Peng, Chang, 2026-05-12 | https://arxiv.org/abs/2605.12493 | https://xiaowu0162.github.io/longmemeval-v2/ | 본문 일부(§1, §4, Table 2, 부록 C, E) | 파일 + Codex(GPT-5.4-mini) baseline의 정확도가 69.9%/68.7%(Small/Medium)로 저자의 RAG 방식(58.6%/57.0%)보다 높고 질문당 지연이 177~186초(Table 2), 제품 버전·API 사용을 명시 |
| S211 | χ-Bench: Can AI Agents Automate End-to-End, Long-Horizon, Policy-Rich Healthcare Workflows? | Chen 외, v4 2026-10-29 | https://arxiv.org/abs/2605.16679 | 명시 없음(Harbor: https://github.com/harbor-framework/harbor 가 참고문헌에 있음) | 본문 일부(§4.1, §4.4, 부록 E) | Claude Code 2.1.123·Codex 0.128.0 버전을 표로 고정하고 과제당 3회, pass^3와 비용을 보고 |
| S212 | Benchmarks as Software: Terminal-Bench and the Case for Continuous Benchmarks | Buchanan, Zhou, Linderman, Ré, 2026-11-05 | https://arxiv.org/abs/2611.08417 | https://github.com/harbor-framework/terminal-bench-2-1 | 본문 일부(§3, §6, 부록 B) | harness 격차(약 20pp)의 대부분이 시간 상한 효과였다. 자원 상한은 측정 명세의 일부 |
| S213 | Terminal-Bench: Benchmarking Agents on Hard, Realistic Tasks in Command Line Interfaces | Merrill 외, arXiv 2601.11868 (ICLR 2026) | https://arxiv.org/abs/2601.11868 | https://github.com/laude-institute/terminal-bench-experiments (2차 출처가 언급, 미열람) | 2차 출처(검색 요약) | Harbor harness로 Claude Code·Codex CLI 평가. 본문은 읽지 못했다 |

(공식 문서 URL은 A1 표의 출처 열에 있다. 저장소의 references/catalog.tsv에 같은 항목이 있는지는 확인하지 않았다.)

## C. 결정이 필요한 것, 그리고 PROPOSAL에 대한 수정 의견

| # | 내용 | 근거 |
|---|---|---|
| D1 | 구독 로그인으로 무인 호출을 하는 것을 사용자가 받아들이는가. 문서상 막는 문장은 찾지 못했으나 「ordinary, individual usage」 가정과 「Agent SDK 개발자는 API 키」 권고가 있고, 선례(S173)는 API를 썼다 | A1.1, A6 |
| D2 | 제품 모델·effort 선택(예: Claude는 haiku 5.5 또는 sonnet 5.5, Codex는 gpt-6.2 계열 중 하나). 선택은 계획 작성자 몫이다. 이 조사는 고르지 않았다 | A2 |
| D3 | CODEX_HOME 분리 여부(인증 링크를 만드는 것은 사람이 한다). 분리하지 않으면 사용자 rollout·AGENTS.md가 섞인다 | A2.2, A4 |
| D4 | 규모 L을 제품에서 돌릴지. 한 세션 이어넣기는 제곱으로 커진다(400K에서 약 90M 논리 token). 돌린다면 조각 크기를 키운다 | A5.2 |
| D5 | agy를 사람이 소수 run만 돌릴지, 돌린다면 arm 범위 | A1.3, A2.3 |
| D6 | 하루 상한(A5.4의 60%/10pp/80%/70%)의 숫자 확정 | A5.4 |
| D7 | `CLAUDE_CODE_DISABLE_FEATURE_FLAGS=1`로 서버 flag를 얼리는 것이 「제품 그대로」인지 | A4 |

PROPOSAL에 대한 수정·반증 요약

- B(층 R): 「추가 금전 비용이 없다」는 맞다. 다만 비용은 한도(주간)로 나타나고, API 키가 환경에 섞이면 곧바로 과금으로 바뀐다(A4의 `env -u`가 필수).
- B(agy): 약관은 headless를 명시 허용한다. 호스트의 금지는 운영 판단으로 유지해도 되나 근거는 약관이 아니다.
- C(규모 S): 층 R에서는 「D의 한도 대비 비율(한도 안/근처/초과)」을 만들 수 없다. 제품 창(Claude 1M, Codex 828,400)에 비해 D가 작고, 오히려 제품 고정 overhead가 크다. 층 R의 규모 S는 「한도 안」 한 칸이며, 근처·초과는 규모 L에서 `CLAUDE_CODE_DISABLE_1M_CONTEXT=1`(창 200K) 같은 인위 축소로만 만든다(제안, spike 필요).
- 제품 자동 compaction은 규모 S에서 거의 일어나지 않는다. arm `ctx-compact`는 (가) harness 요약(요약 길이 고정 가능)을 층 R의 주 방식으로 두고 (나)는 보조로 두기를 제안한다.
- 정직한 상한: 층 R의 모든 값은 「참고선」 등급이며, 제품·버전·날짜를 붙인다. 결정론적 통제는 층 S에서만 약속한다.

끝.
