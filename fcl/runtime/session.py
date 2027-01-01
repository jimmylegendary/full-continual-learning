"""세션 하나: 상태 전이, 칸, 구간 시계, state digest(docs/18 §2.1·§5.1·§10.1).

runtime은 군이 무엇인지 모른다. 군의 어댑터에는 조각과 질문을 하나씩 넘기고, 어느 칸의 어느
조각·문항인지는 여기서 정한다.

**여는 차례.** 요청과 설정의 검사 → backend 열기 → 가중치의 hash → 어댑터 열기 → manifest 봉인 →
군의 기록 → 준비 구간의 행 → 응답. 봉인 앞에는 run 폴더에 아무것도 쓰지 않고, 그 사이에 군이 모델이나 계량기를
부르면(거부된 것을 군이 삼켜도) 세션을 열지 않는다. 모델 적재는 준비 구간의 시간이다. 봉인한
뒤에는 준비 구간이 wall 상한을 이미 넘겼어도 세션을 열고 다음 요청에서 막는다: 그래야 그 run도
닫혀서 `DONE`이 남는다. 봉인한 뒤라도 응답을 돌려주기 전에 실패하면 그 시작이 run 폴더와 상태 폴더에 만든
것을 지우고 두 폴더의 잠금을 푼다(`abandon`). 응답을 만드는 쪽(`server`)의 실패도 같다. 이은 run의 시작은
복원하기 앞에 아무것도 쓰지 않으므로 잠금만 푼다.

**잠금 둘.** 상태 폴더의 잠금은 가장 먼저 쥐고, run 폴더의 것(`recorder.RunLock`)은 manifest를 쓰기 앞이나
(새 run) 중단 이벤트를 읽기 앞에(이은 run) 쥔다. 세션이 살아 있는 동안 둘 다 쥐고, 끝날 때는 run 폴더의
것부터 놓는다: 상태 폴더의 잠금이 풀린 것을 본 쪽은 정상으로 끝난 세션의 run 폴더도 풀린 것으로 본다. run
폴더를 다른 세션이 쥐고 있으면 STATE_LOCKED이고 아무것도 바뀌지 않는다. 같은 host의 프로세스 사이에서만
뜻이 있다.

**칸.** 차례는 설정의 칸 목록이다. 지금까지 받은 서로 다른 조각의 수(철회해도 줄지 않는다)를 칸의
누적 조각 수와 견주어 경계를 지킨다. 다음 칸은 과제 뒤의 `reopen: true`인 요청이 연다: 새 조각이 있으면
experience_add, 없으면 end_feed 하나다. 앞 칸에서 과제를 받았는지는 여기서 보지 않는다(닫을 때의
자기 점검이 잡는다). 세계 없는 세션은 칸이 `in` 하나이고 경계가 없으며, 다시 연 투입도 같은 칸이다.
앞선 end_feed 뒤에 넣거나 철회·교체한 것이 없이 받은 end_feed는 state를 바꾸지 않아야 한다: 새 조각 없이
연 다음 칸과, 투입을 끝낸 저장본을 복원한 뒤가 그렇다. 바뀌었으면 구간과 크기의 행을 남긴 뒤 INTERNAL로
세션을 끝낸다. 크기 상한을 함께 넘겼어도 같다.

**투입이 끝났는가.** 값 하나(`_feed_ended`)로 안다. 새 조각을 넣거나 철회·교체하거나 재우거나 store의 항목을 옮기는
요청이 군을 부르기 앞에 거짓이 되고, 그 요청이 뒤에 실패하거나 상한을 넘겼어도 거짓으로 남는다. end_feed가 투입 구간을 닫을
때 참이 된다. 저장본의 `feed_ended`가 이 값이고 복원은 저장본의 값으로 돌아간다. 세션의 상태로 대신하지
않는다: 실패한 요청은 상태를 옮기지 않아, 과제 뒤의 교체가 상한을 넘기면 상태는 투입 닫힘에 머문다.
세계가 있는 run을 닫을 때 투입이나 Sleep 구간이 열려 있거나, 조각을 받은 적이 있는데 이 값이 거짓이면 그 칸의
투입이 끝나지 않은 것이라 `DONE`이 INVALID다. 중단하면 그렇지 않다: 이은 세션이 끝낸다. 이은 세션이
복원만 하고 닫으면 여기에 걸린다. sleep이나 store가 있는 군은 조각 없이 투입이나 Sleep만 열었어도 같다.

**구간.** 투입은 첫 조각을 받은 때부터 end_feed의 처리가 끝난 때까지, 과제는 첫 질문을 받은 때부터
마지막 답까지다. 과제 구간은 다음 투입이나 shutdown이 와야 끝난 줄 알므로 마지막 답의 때를 적어
두었다가 그때로 닫는다. 요청을 받은 직후의 시간 대조도 열린 과제 구간을 그때까지만 센다. 묶음은 둘째
문항부터 군에 묻기 앞마다 같은 대조를 한다: 같은 문항을 낱 질문으로 보낸 것과 같은 자리에서 멈춘다.

과제 구간의 `n_inputs`(와 `segment-close`의 `count`)는 그 칸에서 처음 물은 문항의 수다. 뒤의 구간에서 다시
물은 문항은 들지 않으므로 칸의 합은 그 칸에서 물은 서로 다른 문항의 수이고, 어디서 끊어 이어도 같다.
답하지 못한 질문과 모델을 부르지 않은 질문도 군에 물은 것이면 든다.

**모델 연산의 창.** 군이 모델과 계량기를 쓸 수 있는 때는 feed_piece, end_feed, retract_source,
replace_source, sleep, store의 이동, ask, fork_probe 안이고 구간이 열려 있을 때뿐이다(`meter.window`). save, restore,
diff, store의 조회, state_digest와 여는 중에 부른 것은 forward 앞에서 거부된다. 창 밖의 save, restore, diff, store의
조회와 구간 없이 받은 end_feed에서는 군이 그 거부를 삼키고 돌아왔어도 요청이 BAD_REQUEST로 끝난다(`_heard`). 응답과 그 뒤가
삼키지 않은 군과 같다: 저장본은 제자리에 놓이지 않고, restore와 end_feed는 세션을 끝내며, save와 diff와 조회는
그 요청만 실패한다. 그 셋의 뒤에 재는 state digest가 이것보다 앞선다.

**닫지 않은 autograd 블록.** 창 안의 호출은 `backend.autograd()`로 연 블록을 스스로 닫고 끝나야 한다. 연 채
끝나면(돌아왔든 예외로 나왔든) 세션이 backend에 닫게 해서 그때까지의 행과 원시 줄을 그 구간에 남기고,
INTERNAL로 세션을 끝낸다. 군의 호출이 다른 오류로 끝났거나 예산을 함께 넘겼어도 INTERNAL이고 `DONE`은
INVALID다. 열린 블록을 보고 닫는 자리(`watch_blocks`)는 runtime 안의 약속이라 계약의 `Backend`에 없다.

**기반 가중치.** backend를 연 직후와 닫기 직전에 가중치의 hash를 재어 시작과 끝의 이벤트에 적는다.
다르면 중단 설정이어도 중단하지 않고 `DONE`이 INVALID다. 이은 세션은 연 직후의 값이 중단할 때의
것과 같아야 한다.

**읽기 방식.** 설정에 `readout_mode`가 있으면 manifest에 봉인되고, 다른 방식의 질문은 과제 구간을
열기 전에 거부한다. 없으면 어느 방식이든 받는다.

**state digest.** 세션은 마지막으로 잰 digest와, 그 뒤로 state를 바꾸는 군의 호출(feed_piece, retract_source,
replace_source, sleep, store의 이동, restore, 그리고 「투입이 끝났는가」가 거짓인 채 부른 end_feed)을 불렀는지를 안다. 부르지
않았으면 state는 그대로여야 한다. 재는 자리마다 마지막 값과 견주고 새 값을 마지막 값으로 둔다:

- 과제 구간을 연 뒤(재는 시간은 과제의 것이다), 질문마다 군에 묻기 앞과 답한 뒤, 과제 구간을 닫을 때
- 투입이나 Sleep 구간을 연 뒤. 군을 부르기 앞이고 source ledger에 줄을 쓰기 앞이다. 투입 구간을 연 채 닫는 때도 본다
- 이미 열린 투입 구간에서 조각, 철회, 교체, store의 이동, 복원, end_feed, sleep을 받았고 마지막 값이 지금의 것일 때(sleep은 그 구간을
  닫으면서 잰다). 그 구간에서 save, diff, fork_probe, store, 철회, 교체, 복원이 잰 뒤에 처음 오는 요청이 그렇다. 여기도 군을 부르기 앞이고 source
  ledger에 줄을 쓰기 앞이다. 군을 부르지 않는 요청(이미 유효한 조각만 받았다)에서는 재지 않는다
- save, diff, store의 조회, fork_probe의 앞과 뒤(문항이 여럿이어도 요청마다 한 번씩), 넣은 것 없이 받은 end_feed를 부르기 바로 앞, 중단할 저장본을 고르기 앞

다르면 STATE_MUTATED다. `state-mutated` 이벤트 하나를 남기고 그 뒤로 status와 shutdown만 받으며, 중단하지
않고 `DONE`은 INVALID다. 이벤트를 쓰기 앞에 끝낸 세션으로 표시하므로 쓰지 못해도 끝난 세션이다. 질문의 앞이나
과제 구간을 열 때 다르면 그 질문은 군에 가지 않고 물은 것으로 세지도 않는다. save, diff, 조회의 뒤의 값은 그
호출이 예외로 끝났어도 재고, 그 결과가 호출의 예외보다 앞선다. 재지 못하면 state가 그대로인지 모르므로
INTERNAL로 똑같이 끝낸다. state를 바꾸는 요청이 도중에 예외로 끝나도 state를 믿을 수 없으므로 같다.
블록을 연 채 끝난 질문은 state digest를 재지 못한 질문과 같은 꼴로 끝난다: digest 없는 `asked`만 남기고
답은 버린다.

STATE_MUTATED로 세션을 끝내는 것은 여기서 잰 digest뿐이다. 군의 ask, fork_probe, save, diff, 조회가 스스로 올린
STATE_MUTATED는 digest가 그대로면 그 요청의 실패일 뿐이다. status가 싣는 digest는 견주지 않고 마지막
값으로 삼지도 않는다. 재는 횟수는 요청의 종류, 묶음의 문항 수, 마지막 값이 지금의 것인가로 정해진다. 조각마다
재지 않으므로 조각의 수와는 무관하다.

**한계.** 조각과 조각 사이(마지막으로 잰 뒤에 state를 바꾸는 호출이 있은 때)에 요청 없이 바뀐 state는 견줄
값이 없어 잡지 못한다. 조각 다음에 온 것이 다른 요청이나 shutdown이어도 같다: 거기서 처음 잰 값이 이미 바뀐
state의 것이다. 투입이나 과제를 열기 앞에 준비 구간에서 하는 복원도 부르기 앞에 재지 않는다: 복원한 뒤의 값만
저장본과 견준다.

**예산에 끊긴 state 변경.** 군의 feed_piece, end_feed, retract_source, replace_source, sleep, store의
이동이 BUDGET_EXCEEDED로 끝나면 state가 source ledger와 맞는지 모른다. 응답은 BUDGET_EXCEEDED이고 세션은 끝내지 않지만 그
run은 중단하지 않으며 `DONE`은 INVALID다. 군이 결과를 돌려준 뒤에 여기서 크기를 적다가 넘긴 것은 들지 않는다. 끊긴 Sleep의 구간은 열린 채
남고 닫을 때 닫는다. 군의 restore는 이들과 다르다: 아래의 「예외로 끝난 복원」이다.

**실패한 질문.** 군의 ask가 예외로 끝났거나 그 답이 응답의 형식에 맞지 않으면 `asked` 뒤에
`ask-failed` 이벤트가 문항과 오류 코드를 남기고 세션은 이어진다. 상한을 넘긴 질문과 세션을 끝낸 질문의
까닭은 `DONE`이 말한다.

**저장과 복원.** `save`는 어느 때나 되고 state를 바꾸지 않는다. 바꾼 save는 저장본을 제자리에 놓기 앞에
멈추므로 상태 폴더의 저장본과 판이 그 요청 앞과 같다. 제자리에 놓은 뒤에 실패한 저장
(`state_store.UnfinishedSave`)은 INTERNAL이고 저장한 것으로 치지 않는다: `save` 이벤트가 없고, 다음
저장본의 부모도 복원할 수 있는 저장본도 아니다. 세션은 이어지지만 `DONE`이 INVALID다. `restore` 뒤에는
투입 열림이다.
이 프로세스가 투입이나 과제를 아직 열지 않았으면 준비 구간에서 복원하고 복원한 크기를 state 행으로
적는다. 그 저장본의 칸이 투입을 끝낸 것이면 end_feed는 구간 없이 지나가고 바로 과제를 열 수 있다.
투입이나 과제를 연 뒤의 복원은 같은 칸의 투입 구간에서 한다. 지난 칸의 저장본으로는 돌아가지 않는다.

**예외로 끝난 복원.** 군의 restore가 예외로 끝나면 state가 저장본의 것인지, 그 앞의 것인지, 그 사이의
것인지 모른다. 코드가 무엇이든, BUDGET_EXCEEDED여도 세션을 끝낸다: 응답은 군이 올린 코드 그대로이고, 그
뒤로 status와 shutdown만 받으며, 중단하지 않고 `DONE`은 INVALID다(이유 `restore failed with <코드>`).
source ledger에는 줄을 쓰지 않는다. 예산의 코드를 군이 스스로 올렸든 군이 그 안에서 부른 계량기가 올렸든
같다. 군이 돌아온 뒤에 여기서 크기를 적다가 넘긴 복원은 들지 않는다: state는 저장본의 것이고, 세션을 끝내지
않는다. 복원을 기다리는 이은 세션도 끝나지만 run은 중단된 그대로다.

**복원할 저장본의 출처.** 군의 restore를 부르기 전에 저장본이 이 run의 것인지, 가리키는 줄이 source
ledger에 있는지, 그 줄까지 재생한 유효한 root의 차례와 받은 수가 저장본의 것과 같은지, source ledger의
파일이 이 세션이 쓴 그대로인지, 그 저장본이 이 run이 그 이름으로 마지막에 저장한 것인지 본다. 다르면
LEDGER_MISMATCH이고 세션은 그 요청 바로 앞의 모습 그대로 이어진다. 마지막 것은 이름마다 bundle manifest의
sha256으로 견준다: 저장할 때마다 기억하고, 이은 세션은 `events.jsonl`의 `save`와 `suspend`에서 다시 만든다.
run 이름이 같은 다른 실행의 저장본이 이것으로 갈린다.

**철회와 교체.** 남을 조각을 차례대로 어댑터에 주어 state를 다시 만든다. 어댑터가 끝나고 만든 글의
검사를 마치면 source ledger에 줄을 덧붙인다. 같은 칸의 투입 구간에서 하며 과제 뒤에는 그 투입을
다시 연다. 새 입력이 아니므로 구간의
`n_inputs`에 들지 않고 `rebuild` 이벤트로 남는다. 다시 만든 크기는 순번 없는 state 행으로 장부에
실리고, state_bytes 상한을 넘으면 그 자리에서 BUDGET_EXCEEDED로 멈춘다. 투입의 끝(end_feed)과 투입
구간에서 한 복원의 크기도 같은 꼴의 행이다.

**Sleep.** 투입과 다른, 같은 칸의 `sleep` 구간에서 군의 sleep을 한 번 부른다. 열린 투입이나 과제 구간은 먼저
닫는다. 크기 한 줄과 `slept` 이벤트가 남고, 무엇을 했는지는 따지지 않는다: digest가 그대로여도 되고 조각이 없는
때에도 받는다. 그 뒤의 조각, 이동, 철회, end_feed는 같은 칸의 새 투입 구간을 연다.

**store.** 조회(ls, show)는 diff와 같다: 장부와 이벤트에 남는 것이 없고 투입을 다시 열지 않으며, 응답의 크기는
세션이 아는 것이다. 이동(offload, load)은 철회처럼 투입 구간 안의 state 변경이다. 이동 앞에 같은 id의 show를
조회로 먼저 부른다: 변경 도중의 예외는 세션을 끝내므로 모르는 id를 거기서 거른다. `stored` 이벤트와 크기 한 줄이
남고, 이동의 행(`store_move`)은 군이 적는다. 옮긴 뒤의 digest가 앞과 같은지는 따지지 않는다. 층의 용량이나 언제
내릴지 같은 정책은 여기에 없다.

**칸을 잇는 run의 Sleep.** Sleep은 세션의 state를 바꾼다. 칸의 경계마다 복사본에서 재우고 다음 칸을 재우지 않은
state에서 잇는 길은 runtime에 없다. 칸마다 run을 하나씩 돌거나, 군이 Sleep 앞과 뒤의 state를 함께 들고 다음 조각이
오면 앞의 것으로 이어 간다. 어느 쪽인지는 군이 정한다. 과제 뒤에 다시 연 Sleep과 이동은 같은 칸에서 다시 물어야
채점이 받는다: 그 칸의 답이 마지막 state의 것이어야 한다.

**중단.** 설정의 `on_shutdown`이 `suspend`이면 shutdown은 열린 구간을 닫고, 마지막 저장본이 지금
state의 것이 아니면 스스로 저장하고(그 저장본 뒤에 Sleep이나 이동이 있었으면 digest가 같아도 저장한다: 층의
자리처럼 digest에 들지 않는 것이 바뀌었을 수 있다), 끝나지 않은 장부의 자기 점검을 지난 다음 `suspend` 이벤트로
끝낸다. 다음 프로세스의 시계로는 이 프로세스의 구간을 닫을 수 없어 여기서 닫는다. `DONE`을 INVALID로
만들 까닭이 이미 있는 run은 중단하지 않고 끝낸다: 바뀐 state, 예산에 끊긴 state 변경, 예외로 끝난 복원,
끝나지 않은 저장이 그렇다. 스스로 한 저장이나 자기 점검에서 그것이 드러나도 같다. `DONE`의 이유는 찾을 수
있는 것의 전부가 아닐 수 있다: 까닭이 이미 있는 run은 중단할 때의 source ledger와 저장본을 다시 읽지 않고,
이유의 글은 정한 길이에서 잘린다(`recorder`).

**다시 읽는 파일.** shutdown은 무엇을 쓰기 앞에 봉인한 manifest와 기록 파일이 그대로인지 본다
(`recorder.changed_files`). source ledger의 파일이 이 세션이 쓴 그대로인지는 네 자리에서 본다: 닫을 때(설정이
무엇이든, 저장한 적이 있든 없든), 중단 앞, 저장 앞, 복원 앞. 저장과 복원은 다르면 LEDGER_MISMATCH로
거부한다. 중단 이벤트에 실을 저장본은 상태 폴더에서 다시 읽어 견준다. 어긋난 것을 본 run은 중단하지 않고
`DONE`이 INVALID다. 복원을 기다리는 이은 세션은 다르다: 거부만 하고, 닫으면 run은 중단된 그대로다.

**이어하기.** 중단된 run 폴더로 온 session_start는 `recorder.read_suspension`의 대조(중단 이벤트에 이을 때
쓰는 값이 다 있는지도 여기서 본다), 저장본과 source ledger의 대조, manifest의 대조
(`recorder.check_same_run`), 가중치의 대조를 모두 지나야 그 run을 잇는다. 중단 이벤트의 `tier`와
`state_digest`는 sha256으로 확인한 저장본의 기록과 견준다. 칸의 누적 조각 수는 run
manifest에 자리가 없어 저장본의 `replay_recipe`와 견준다. 이은 세션은 그 저장본을 복원하기 전에는
restore, status, models_check, shutdown만 받고, 그 앞에 끝나면 run 폴더를 바꾸지 않는다. 준비 구간은
세션을 연 때부터 복원이 끝난 때까지다.

**diff.** 능력을 켠 군의 목록을 그대로 싣는다. 투입이 열려 있든 닫혀 있든 되고 장부와 세션의 상태를
바꾸지 않는다. 앞뒤의 state digest가 다르면 질문과 같은 길로 세션을 끝낸다.

**복사본에 묻기(fork_probe).** 군이 state의 복사본에 묻고 복사본을 버린다. 학습 도중의 곡선과 바닥 조건을 재는
데 쓰고 채점하지 않는다. 문항마다 군을 한 번씩 부르므로 호출 행의 문항 id를 안다. 대신 군이 문항마다 복사본을
새로 만든다: 큰 state에서는 그 비용이 문항의 수만큼 든다. 답은 응답과 원시 줄(`outputs/calls.jsonl`)에만 있다.
예측에도 물은 횟수에도 구간의 `n_inputs`에도 들지 않고, 호출 행은 `probe`가 참이며 `ask_index`가 없다.
호출 수, token, 시간은 다른 호출처럼 예산에 든다.

- 열린 구간이 있으면 그 안에서 한다. 없으면 「투입이 끝났는가」가 거짓일 때 지금 칸의 투입 구간을, 참일 때 과제
  구간을 열고, 묻기가 실패했어도 닫는다. 투입을 끝낸 저장본을 복원한 바로 뒤에 연 과제 구간은 닫은 다음 시계를
  투입으로 되돌린다: 세션의 상태는 투입 열림 그대로이고 조각과 철회를 받는다. 준비 구간에 적히는 것은 없다.
- 요청마다 `probed` 이벤트 하나가 답한 문항의 수(`count`), 걸린 시간(`elapsed_ms`: 앞의 digest를 재기 시작한 때부터 뒤의
  digest를 잰 때까지), 뒤의 digest를 남긴다. 실패한 묻기도 같고, 재지 못했으면 digest가 없다. 군에 가지 않은
  묻기(형식, 읽기 방식, 앞의 digest가 다름)에는 없다.
- 과제 구간의 시간은 첫 질문부터 마지막 일까지라 질문과 복사본에 묻기 사이에 쉰 시간도 든다. `elapsed_ms`는
  복사본에 묻는 데 든 시간만이고 그 앞의 쉰 시간은 드러내지 않는다.

**checkpoint.** 학습이 끝난 것을 담은 파일 하나다. 푼 경로가 일반 파일인지와 정답 폴더 아래가 아닌지를 보고 그
bytes의 sha256을 재어(`manifest.checkpoint_file`) 응답, run manifest, 저장본에 적고, 군에는 푼 경로를 준다. 경로와
파일 이름은 기록에 남지 않는다. 이어받기와 복원은 이 hash로 견주고 다르면 REVISION_MISMATCH다. 파일의 내용은 보지
않는다. **한계:** 여기서 hash를 잰 뒤 군이 읽기 앞에 파일이 바뀌는 것은 잡지 못한다.

**능력 목록.** 응답과 상태 전이가 쓰는 목록은 군이 표시한 것이다.
"""

from __future__ import annotations

import os
import re
import secrets
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import replace
from functools import partial
from pathlib import Path

from fcl.contracts import registry
from fcl.contracts.adapter import (
    Answer,
    Backend,
    BackendSpec,
    GeneratedText,
    GroupAdapter,
    SessionSpec,
    SourcePiece,
    StateChange,
    StateSize,
    arm_manifest_sha256,
    trim_generated_text,
)
from fcl.contracts.budget import Budget
from fcl.contracts.canon import json_bytes, parse_json, root_id, sha256_file, sha256_hex
from fcl.contracts.clock import SegmentClock
from fcl.contracts.diagnostic import DIAGNOSTIC_ARMS, DiagnosticPart, checked_path, read_input
from fcl.contracts.errors import (
    BUDGET_EXCEEDED,
    FEED_CLOSED,
    INTERNAL,
    LEDGER_MISMATCH,
    REVISION_MISMATCH,
    STATE_LOCKED,
    STATE_MUTATED,
    UNSUPPORTED_OP,
    ContractError,
    FormatError,
)
from fcl.contracts.files import WORLD_MANIFEST_NAME, Question, question_request_sha256
from fcl.contracts.meter import MeterContext
from fcl.contracts.protocol import STORE_READS, Request, Response, State, next_state
from fcl.contracts.vocab import RENDERINGS
from fcl.runtime.code_state import lock_sha256, read_code_state
from fcl.runtime.config import RunConfig
from fcl.runtime.facts import host_state
from fcl.runtime.manifest import checkpoint_file, is_run_id
from fcl.runtime.meter import BudgetMeter
from fcl.runtime.paths import check_under_results, runs_dir
from fcl.runtime.recorder import (
    COMPACT_CHECKPOINT,
    COMPACT_RECORD,
    DERIVED_NAME,
    MODEL_RECORDS_NAME,
    PUBLICATION_PATTERN,
    RunLock,
    RunRecorder,
    Suspension,
    build_run_manifest,
    check_same_run,
    contaminated,
    public_error_reason,
    read_suspension,
)
from fcl.runtime.source_ledger import SOURCE_LEDGER_NAME, SourceLedger, SourceUpdate
from fcl.runtime.state_store import Bundle, StateStore, UnfinishedSave


def reply(request: Request, data: Mapping, usage: Mapping | None = None) -> Response:
    """그 요청에 맞는 성공 응답. 맞지 않으면 요청이 아니라 답을 만든 쪽의 잘못이다(INTERNAL)."""
    record = {"req_id": request.req_id, "ok": True, "data": data, "usage": usage, "error": None}
    try:
        return Response.from_record(parse_json(json_bytes(record)), request)
    except FormatError as error:
        raise ContractError(INTERNAL, f"{request.op}: {error.message}") from None


def _answer_record(question: Question, mode: str, answer: Answer) -> dict:
    """군의 답 하나를 그 질문의 응답의 형식으로 본 것. 맞지 않으면 INTERNAL이다."""
    asked = Request("answer", "ask", {**question.to_record(), "mode": mode})
    return dict(reply(asked, answer.to_record()).data)


def _code(error: Exception) -> str:
    """계약의 오류면 그 코드, 다른 예외면 INTERNAL."""
    return error.code if isinstance(error, ContractError) else INTERNAL


def _name(error: Exception) -> str:
    """까닭에 적는 이름. 예외의 글은 싣지 않는다(경로나 정보의 본문이 들 수 있다)."""
    return error.code if isinstance(error, ContractError) else type(error).__name__


def check_opened(asked: BackendSpec, backend: Backend) -> None:
    """backend가 연 것이 청한 것인가. 다른 자리에 올린 모델의 수는 다른 조건의 것이다."""
    opened, record = backend.spec, backend.model_record
    if not asked.model_id == opened.model_id == record["id"]:
        raise ContractError(REVISION_MISMATCH, "the backend opened another model")
    if opened.revision != record["revision"] or asked.revision not in (None, opened.revision):
        raise ContractError(REVISION_MISMATCH, "the backend opened another revision")
    for name in ("device", "dtype", "served_w"):
        if getattr(opened, name) != getattr(asked, name):
            raise ContractError(INTERNAL, f"the backend opened another {name}")


def arm_settings(adapter: GroupAdapter) -> tuple[Mapping, str]:
    """arm의 설정과 그 hash. runtime이 arm 설정을 얻는 유일한 자리다.

    계약의 `GroupAdapter.arm_manifest`를 부르고 hash는 계약의 `arm_manifest_sha256`으로 낸다. 설정에는
    run manifest의 decode에 적을 `max_new_tokens`가 꼭 있어야 한다. `stop_rule`은 없으면 backend의
    기본값이다.
    """
    settings = adapter.arm_manifest()
    if not isinstance(settings, Mapping) or "max_new_tokens" not in settings:
        raise ContractError(INTERNAL, "the group gives no arm manifest with max_new_tokens")
    return settings, arm_manifest_sha256(settings)


class _WorkTime:
    """구간 시계가 읽는 두 시계. `at` 안에서는 적어 둔 때를 돌려준다."""

    def __init__(self, monotonic_ns: Callable[[], int], utc_now: Callable[[], str]):
        self._sources = (monotonic_ns, utc_now)
        self._held: tuple[int, str] | None = None

    def now(self) -> tuple[int, str]:
        return self.monotonic_ns(), self.utc_now()

    def monotonic_ns(self) -> int:
        return self._sources[0]() if self._held is None else self._held[0]

    def utc_now(self) -> str:
        return self._sources[1]() if self._held is None else self._held[1]

    @contextmanager
    def at(self, moment: tuple[int, str]) -> Iterator[None]:
        self._held = moment
        try:
            yield
        finally:
            self._held = None


def _is_free(path: Path) -> bool:
    return not path.exists() or (path.is_dir() and not any(path.iterdir()))


def _checked_spec(payload: Mapping, config: RunConfig) -> tuple[SessionSpec, str | None]:
    """요청과 설정의 검사 가운데 폴더를 만들고 모델을 열기 앞에 할 수 있는 것. 경로는 푼 것으로 바꾼다.

    checkpoint의 sha256을 함께 돌려준다. 없으면 None이다.
    """
    spec = SessionSpec(**payload)
    registry.check_arm(spec.group, spec.arm)
    if (spec.seeds["world_seed"] is None) != (config.world is None):
        raise FormatError("world_seed goes with the world of the config, and only with it")
    run_dir = check_under_results(spec.run_dir, os.environ)
    runs_dir(run_dir.parent, os.environ)  # 결과 폴더 자체는 run 폴더가 될 수 없다
    state_dir = check_under_results(spec.state_dir, os.environ)
    if not is_run_id(run_dir.name):
        raise FormatError("the name of the run folder is the run id and has another form")
    if run_dir.is_relative_to(state_dir) or state_dir.is_relative_to(run_dir):
        raise FormatError("the run folder and the state folder are apart")
    spec = replace(spec, run_dir=str(run_dir), state_dir=str(state_dir))
    if config.diagnostic_input is not None:
        if config.world is None or config.diagnostic_input_sha256 is None:
            raise FormatError("diagnostic input needs a world and the expected SHA-256")
        if spec.group != "transformer" or spec.arm not in DIAGNOSTIC_ARMS:
            raise FormatError("diagnostic input needs a diagnostic transformer arm")
        path = checked_path(config.diagnostic_input, outside=(run_dir, state_dir))
        if any(
            os.path.lexists(parent / marker)
            for parent in path.parents
            for marker in (WORLD_MANIFEST_NAME, SOURCE_LEDGER_NAME)
        ):
            raise FormatError("diagnostic input: the transport must be outside world and state folders")
        diagnostic = read_input(path, config.diagnostic_input_sha256)
        expected = {
            **{name: config.world[name] for name in (
                "world_sha256", "split_id", "seal_manifest_sha256"
            )},
            "world_seed": spec.seeds["world_seed"],
            "harness_seed": spec.seeds["harness_seed"],
            "rendering": config.rendering,
            "arm": spec.arm,
        }
        if any(getattr(diagnostic, name) != value for name, value in expected.items()):
            raise FormatError("diagnostic input: the selection does not match the run")
        given = tuple((cell.tier, cell.pieces) for cell in diagnostic.cells.values())
        if given != tuple((tier.name, tier.pieces) for tier in config.tiers):
            raise FormatError("diagnostic input: the tiers do not match the run")
        if unready := [cell.tier for cell in diagnostic.cells.values() if cell.status != "ready"]:
            raise FormatError(f"diagnostic input: NOT RUN for {', '.join(unready)}")
        spec = replace(spec, diagnostic_input=diagnostic)
    elif spec.arm in DIAGNOSTIC_ARMS or config.diagnostic_input_sha256 is not None:
        raise FormatError("a diagnostic arm needs its input file and expected SHA-256")
    if spec.checkpoint is None:
        return spec, None
    path, digest = checkpoint_file(spec.checkpoint)
    return replace(spec, checkpoint=str(path)), digest


class Session:
    """만들면 열린 세션이다. 어디서 실패하든 그 시작이 만든 run 폴더와 상태 폴더는 남지 않고, 있던 것은
    그대로다. 만든 다음에 session_start의 응답을 돌려주지 못한 쪽은 `abandon`을 부른다."""

    def __init__(
        self,
        payload: Mapping,
        *,
        config: RunConfig,
        groups: Mapping[str, str],
        open_backend: Callable[..., Backend],
        code_state: Mapping | None,
        monotonic_ns: Callable[[], int],
        utc_now: Callable[[], str],
    ):
        adapter_class = registry.load_group_adapter(payload["group"], groups)
        self.spec, self._checkpoint_sha256 = _checked_spec(payload, config)
        spec = self.spec
        self.config = config
        self.state = State.FEED_OPEN
        code = dict(code_state) if code_state is not None else read_code_state()
        lock, host = lock_sha256(), host_state()
        # DONE을 INVALID로 만들 까닭. 자기 점검의 것은 닫을 때 더해진다. 코드의 것은 manifest에
        # 남아 이은 세션도 알므로 중단을 막지 않는다.
        self._dirty = ["the code is not the one of its commit (dirty)"] if code["dirty"] else []
        self._reasons: list[str] = []
        self._broken: ContractError | None = None
        self._op = ""  # 처리하고 있는 요청
        self._changing = False  # state를 바꾸는 요청이 일을 시작했다
        self._place = 0  # 설정의 칸 목록에서 지금 칸의 자리
        self._segment: str | None = None  # 열린 구간
        self._size = StateSize()  # 계약의 open_session은 빈 state로 시작한다
        self._asks: Counter = Counter()  # (문항, 칸)마다 물은 횟수
        self._made_count = 0
        self._made_indices: dict[tuple[str, tuple[str, ...]], int] = {}
        self._made_publications: dict[str, int] = {}
        self._compact = False
        self._compact_attempts: list[Mapping] | None = None
        self._worked = False  # 이 시계로 투입이나 과제를 열었다. 그 뒤로는 준비 구간이 없다
        self._feed_ended = False  # 지금 칸의 투입이 끝났고 그 뒤로 넣거나 철회·교체한 것이 없다
        # `_digest`(마지막으로 잰 state digest)가 지금의 것이다: 잰 뒤로 state를 바꾸는 군의 호출을
        # 부르지 않았다
        self._current = False
        self._bundle: Bundle | None = None  # 마지막에 저장했거나 복원한 저장본
        self._bundle_model_records_pos = 0
        # 그 뒤로 Sleep이나 store의 이동을 군에 시켰다: digest가 같아도 그 저장본은 지금의 것이 아닐 수 있다
        self._rearranged = False
        self._saved: dict[str, str] = {}  # 저장본의 이름마다 이 run이 마지막에 저장한 것의 sha256
        self._waiting: Bundle | None = None  # 이은 run이 복원해야 하는 저장본

        run_dir, state_dir = Path(spec.run_dir), Path(spec.state_dir)
        self._utc_now = utc_now
        self._time = _WorkTime(monotonic_ns, utc_now)
        self.recorder: RunRecorder | None = None
        self.store = StateStore(state_dir)  # 여기서 잠근다
        self._run_lock = RunLock(run_dir)  # 새 run이면 봉인할 때 쥔다
        try:
            resumed = None if _is_free(run_dir) else self._read_suspension(run_dir)
            if resumed is not None:
                self._waiting = self._suspended_bundle(resumed)
                self._asks, self._saved = resumed.asks, dict(resumed.saved)
                self._made_count = len(resumed.made)
                for row in resumed.made:
                    self._made_indices[row["text_sha256"], tuple(row["root_ids"])] = row["index"]
                    if "publication" in row:
                        self._made_publications[row["publication"]] = row["index"]
            elif not self.store.fresh:
                raise FormatError("the state folder is not empty")
            self._open(
                resumed, adapter_class, open_backend=open_backend, code=code, lock=lock, host=host
            )
        except BaseException:
            self.abandon()
            raise

    def _read_suspension(self, run_dir: Path) -> Suspension:
        """이을 run의 폴더를 잠근 뒤 중단 기록을 읽는다."""
        try:
            locked = self._run_lock.take()
        except NotADirectoryError:
            raise FormatError("the run folder is already used, and not by a run suspended last") from None
        if not locked:
            raise ContractError(STATE_LOCKED, "another session has this run folder open")
        return read_suspension(run_dir)

    def abandon(self) -> None:
        """시작이 응답을 돌려주기 전에 실패했다. 그 시작이 만든 것만 지우고 잠금을 푼다.

        같은 폴더를 다른 시작이 쓰지 못하도록 잠금은 맨 나중에 푼다. 이은 run이면 잠금만 푼다.
        """
        try:
            if self.recorder is not None:
                self.recorder.withdraw()
            with suppress(OSError):
                self._run_lock.release()
        finally:
            with suppress(OSError):
                self.store.abandon()

    def _suspended_bundle(self, resumed: Suspension) -> Bundle:
        """중단 이벤트가 가리키는 저장본. source ledger도 중단할 때의 것인지 본다.

        이벤트의 칸과 state digest는 그 저장본의 기록과 같아야 한다: `_settle`이 그렇게 적는다.
        """
        found = self.store.folder / SOURCE_LEDGER_NAME
        if not found.is_file() or sha256_file(found) != resumed.event["source_ledger_sha256"]:
            raise ContractError(LEDGER_MISMATCH, "the source ledger is not the suspended one")
        bundle = self.store.read(resumed.event["snapshot"])
        if bundle.sha256 != resumed.event["bundle_sha256"]:
            raise ContractError(LEDGER_MISMATCH, "the snapshot is not the suspended one")
        said, saved = resumed.event, bundle.record
        different = [name for name in ("tier", "state_digest") if said[name] != saved[name]]
        if different:
            message = f"the suspend event and its snapshot differ in {', '.join(different)}"
            raise ContractError(LEDGER_MISMATCH, message)
        return bundle

    def _open(
        self, resumed: Suspension | None, adapter_class: type[GroupAdapter], *,
        open_backend: Callable[..., Backend], code: Mapping, lock: str, host: Mapping,
    ) -> None:  # fmt: skip
        spec, config, utc_now = self.spec, self.config, self._utc_now
        run_dir = Path(spec.run_dir)
        self.clock = SegmentClock(
            run_dir.name,
            monotonic_ns=self._time.monotonic_ns,
            utc_now=self._time.utc_now,
            # 프로세스마다의 값이지만, 이은 run에서는 앞 시계와 다르다는 것이 장부의 전제다
            clock_id=secrets.token_hex(16) if resumed else None,
        )
        self.recorder = RunRecorder(
            run_dir, lock=self._run_lock, utc_now=utc_now, resumed=resumed
        )
        if resumed is not None:
            self._bundle_model_records_pos = self.recorder.model_records_pos()
        self.meter = BudgetMeter(
            self.clock,
            Budget.from_mapping(spec.budget),
            MeterContext(
                model_requested=spec.backend.model_id,
                model_responded=spec.backend.model_id,
                context_limit=spec.served_w,
            ),
            write_row=self.recorder.row,
            write_raw=self.recorder.raw,
            on_exceeded=self._budget_exceeded,
            rows=resumed.rows if resumed else (),
        )
        self._open_prep()
        self.ledger = SourceLedger(spec.state_dir, utc_now=utc_now)
        self.backend = open_backend(
            spec.backend, self.meter, model_dir=config.model_dir,
            raw_sink=self.meter.raw_sink, before_op=self.meter.check_op,
        )  # fmt: skip
        check_opened(spec.backend, self.backend)
        if spec.diagnostic_input is not None:
            if spec.diagnostic_input.tokenizer_sha256 != self.backend.model_record["tokenizer_sha256"]:
                raise FormatError("diagnostic input: tokenizer SHA-256 differs")
        self._weights = self.backend.weights_sha256()
        settings = self._open_adapter(adapter_class)
        self._compact = spec.arm == "ctx-compact" and "compact_recipe_version" in settings
        manifest = build_run_manifest(
            run_id=run_dir.name,
            created_at=resumed.manifest["created_at"] if resumed else utc_now(),
            spec=spec,
            config=config,
            backend=self.backend,
            code=code,
            lock_sha256=lock,
            arm_manifest=settings,
            arm_manifest_sha256=self.arm_manifest_sha256,
            checkpoint_sha256=self._checkpoint_sha256,
        )
        self._origin = self._bundle_origin(manifest["model"])
        if resumed is None:
            self.recorder.seal(
                manifest, host=host, pid=os.getpid(), state_digest=self._digest,
                weights_sha256=self._weights,
            )  # fmt: skip
            if spec.diagnostic_input is not None:
                self.recorder.seal_diagnostic(spec.diagnostic_input)
            self.meter.allow_rows()
            self._drain_records("open_session")
            self._close_prep()
            return
        check_same_run(resumed.manifest, manifest)
        if self._weights != resumed.event["weights_sha256"]:
            raise ContractError(
                REVISION_MISMATCH, "the base weights are not those of the suspended run"
            )
        self._check_origin(self._waiting)
        self.recorder.event(
            "resume", pid=os.getpid(), host=host, contaminated=contaminated(host),
            manifest_sha256=self.recorder.manifest_sha256, snapshot=self._waiting.name,
            bundle_sha256=self._waiting.sha256, weights_sha256=self._weights,
        )  # fmt: skip
        self.meter.allow_rows()  # 준비 구간은 복원이 끝날 때 닫는다
        self._drain_records("open_session")

    def _open_adapter(self, adapter_class: type[GroupAdapter]) -> Mapping:
        """군을 열고 능력, arm 설정, 빈 state의 digest를 읽는다. arm 설정을 돌려준다.

        그 사이에 거부된 모델 연산이나 행이 있으면, 군이 그 예외를 삼켰든 다른 예외로 바꿨든
        INTERNAL이다.
        """
        failure = None
        try:
            self.adapter = adapter_class()
            self.adapter.open_session(self.spec, self.backend, self.meter)
            self.capabilities = tuple(self.adapter.capabilities().names)
            if len(self.config.tiers) > 1 and "reopen_feed" not in self.capabilities:
                raise ContractError(
                    UNSUPPORTED_OP, "more than one tier needs the capability reopen_feed"
                )
            settings, self.arm_manifest_sha256 = arm_settings(self.adapter)
            self._digest, self._current = self.adapter.state_digest(), True
        except Exception as error:
            if not self.meter.refused:
                raise
            failure = error
        if self.meter.refused:
            raise ContractError(
                INTERNAL, "the group used the model or the meter while it was opening"
            ) from failure
        return settings

    def _open_prep(self) -> None:
        self.clock.open("prep")
        self._segment = "prep"

    def _close_prep(self) -> None:
        """지금 state의 크기를 state 행으로 적고 준비 구간을 닫는다. 상한은 다음에 본다."""
        self._note_size()
        self.meter.close_segment()
        self._segment = None

    def _note_size(self) -> None:
        """닫을 구간에 지금 state의 크기를 적는다. 상한을 넘겼어도 구간은 닫아야 하므로 그 예외는
        삼킨다. 닫은 뒤에 `raise_if_exceeded`를 부른다."""
        try:
            self.meter.state(self._size)
        except ContractError as error:
            if error.code != BUDGET_EXCEEDED:
                raise

    # --- 관리 -------------------------------------------------------------------------

    @property
    def tier(self) -> str:
        return self.config.tiers[self._place].name

    def start_data(self) -> dict:
        opened = self.backend.spec
        return {
            "pid": os.getpid(),
            "run_id": self.clock.run_id,
            "group": self.spec.group,
            "arm": self.spec.arm,
            "model": dict(self.backend.model_record),
            "checkpoint_sha256": self._checkpoint_sha256,
            "device": opened.device,
            "dtype": opened.dtype,
            "served_w": opened.served_w,
            "capabilities": list(self.capabilities),
            "arm_manifest_sha256": self.arm_manifest_sha256,
            "state_digest": self._digest,
        }

    def status_data(self) -> dict:
        return {
            "run_id": self.clock.run_id,
            "group": self.spec.group,
            "arm": self.spec.arm,
            "capabilities": list(self.capabilities),
            "pieces": len(self.ledger) if self._waiting is None else 0,  # 복원 전에는 빈 state다
            "state_digest": self.adapter.state_digest(),
        }

    def oracle_blocked(self) -> None:
        self.recorder.event("oracle-blocked", reason="an open of a file under oracle was refused")

    def close(self) -> str:
        """열린 구간을 닫고, 설정대로 run을 끝내거나 중단한다. 끝 상태를 돌려준다."""
        try:
            if self._waiting is not None:  # 이어받지 못했다. run은 중단된 그대로다
                return "SUSPENDED"
            self._reasons += self.recorder.changed_files()
            self._sources_are_intact()  # 아래부터 run 폴더에 쓴다
            unended = self._segment in ("feed", "sleep") or (
                self._was_fed() and not self._feed_ended
            )
            taken = None
            try:
                if self._segment == "task":
                    self._close_task()
                elif self._segment in ("feed", "sleep"):  # 열린 Sleep은 끊긴 것이다
                    self._close_open_feed()
                elif self._segment == "prep":  # 준비 구간의 복원이 실패했다
                    self.meter.close_segment()
                if self.config.on_shutdown == "suspend" and not self._reasons:
                    taken = self._settle()
            except Exception as error:
                self._break(error, "shutdown")
            seen = {
                "rows": self.meter.rows,
                "used": self.meter.used(),
                "tiers": [tier.name for tier in self.config.tiers],
                **self._weights_now(),
            }
            if taken is not None and not self._reasons and self.recorder.suspend(**seen, **taken):
                return "SUSPENDED"
            if unended and self.config.world is not None:
                self._reasons.append("the feed was not ended")
            return self.recorder.finish(
                **seen, reasons=[*self._dirty, *self._reasons], exceeded=self.meter.exceeded
            )
        finally:
            self.release()

    def _was_fed(self) -> bool:
        """이 run이 투입한 적이 있는가.

        원천 장부의 줄은 첫 조각과 함께 생기고 줄지 않는다: 줄이 있으면 조각을 받은 적이 있다. Sleep과
        store의 이동은 조각 없이도 투입을 다시 여므로 그 능력이 있는 군은 연 구간의 행으로도 본다.
        """
        if self.ledger.lines:
            return True
        able = {"sleep", "store"} & set(self.capabilities)
        return bool(able) and any(row["segment"] in ("feed", "sleep") for row in self.meter.rows)

    def _weights_now(self) -> dict:
        """끝 이벤트에 실을 가중치의 hash. 연 직후와 다르거나 재지 못하면 run을 버릴 까닭이다."""
        try:
            now = self.backend.weights_sha256()
        except Exception as error:
            self._reasons.append(f"the base weights could not be read ({type(error).__name__})")
            return {}
        if now != self._weights:
            self._reasons.append("the base weights changed during the session")
        return {"weights_sha256": now}

    def release(self) -> None:
        """run 폴더의 잠금을 풀고 상태 폴더의 잠금을 푼다."""
        try:
            with suppress(OSError):
                self._run_lock.release()
        finally:
            with suppress(OSError):
                self.store.release()

    def _settle(self) -> dict | None:
        """중단 이벤트에 실을 것. 마지막 저장본이 지금 state의 것이 아니거나, 그 뒤에 군 기록이
        늘었거나 Sleep이나 store의 이동이 있었으면 저장한다.

        원천 장부나 그 저장본이 상태 폴더에 그대로 있지 않으면 까닭을 남기고 None이다: 중단해도
        다음 프로세스가 이을 수 없다.
        """
        if not self._sources_are_intact():
            return None
        now = {"state_digest": self._check_state("before the suspension"), **self._cursor()}
        bundle = None if self._rearranged else self._bundle
        if (
            bundle is None
            or any(bundle.record[name] != value for name, value in now.items())
            or self.recorder.model_records_pos() > self._bundle_model_records_pos
        ):
            bundle = self._write_bundle(None)
        try:
            kept = self.store.read(bundle.name).sha256 == bundle.sha256
        except (ContractError, OSError):
            kept = False
        if not kept:
            self._reasons.append("the snapshot in the state folder is not the one that was saved")
            return None
        return {
            "tier": self.tier,
            "snapshot": bundle.name,
            "bundle_sha256": bundle.sha256,
            "state_digest": now["state_digest"],
            "source_ledger_sha256": sha256_file(self.ledger.path),
        }

    def _sources_are_intact(self) -> bool:
        """원천 장부의 파일이 이 세션이 쓴 그대로인가. 아니면 run을 버릴 까닭으로 남긴다.

        복원을 기다리는 세션은 run을 아직 이어받지 않았으므로 남기지 않는다.
        """
        intact = self.ledger.is_intact()
        if not intact and self._waiting is None:
            self._spoil("the source ledger in the state folder is not the one this session wrote")
        return intact

    def _spoil(self, reason: str) -> None:
        """run을 버릴 까닭 하나. 세션은 이어진다. 같은 까닭은 한 번만 적는다."""
        if reason not in self._reasons:
            self._reasons.append(reason)

    def _check_sources(self) -> None:
        if not self._sources_are_intact():
            raise ContractError(LEDGER_MISMATCH, "the source ledger changed outside the session")

    # --- 요청 -------------------------------------------------------------------------

    def check_running(self) -> None:
        """군과 모델을 부를 수 있는 세션인가. status와 shutdown은 묻지 않는다."""
        if self._broken is not None:
            raise ContractError(self._broken.code, self._broken.message)
        if self._waiting is not None:  # 상한을 넘긴 채 중단된 run도 이어받아야 닫을 수 있다
            return
        # 여기서 run을 닫으면 장부에 남을 시간과 견준다. 과제 구간은 마지막 답에서 끝난다.
        if self._segment == "task":
            with self._time.at(self._last_work):
                self.meter.check_request()
        else:
            self.meter.check_request()

    def handle(self, request: Request) -> Response:
        """세션이 열린 뒤의 요청 하나. 실패한 요청은 상태를 바꾸지 않는다."""
        if self._waiting is not None and request.op != "restore":
            raise FormatError(
                f"this run was suspended; restore the snapshot {self._waiting.name} first"
            )
        after = next_state(self.state, request.op, self.capabilities, request.payload)
        steps = {
            "experience_add": self._experience_add,
            "end_feed": self._end_feed,
            "ask": self._ask,
            "task_batch": self._task_batch,
            "save": self._save,
            "restore": self._restore,
            "source_retract": self._source_retract,
            "source_replace": self._source_replace,
            "sleep": self._sleep,
            "store": self._store,
            "diff": self._diff,
            "fork_probe": self._fork_probe,
        }
        used, start = self.meter.used(), self.clock.mark()
        self._op, self._changing = request.op, False
        try:
            data = steps[request.op](request.payload)
            response = reply(request, data, self._usage(used, start))
        except Exception as error:
            # 예산은 뺀다: 여기서 견주는 때는 군을 부르기 앞이거나 군이 돌아온 뒤라 state를 안다. 군의
            # 호출이 그 코드로 끝난 것은 부른 자리가 본다(`_group_call`, `_restore`)
            if self._changing and _code(error) != BUDGET_EXCEEDED:
                self._break(error, request.op)
            raise
        self.state = after
        return response

    def _usage(self, before: Mapping, start) -> dict:
        after = self.meter.used()
        counted = ("calls", "tokens_in", "tokens_out", "tool_calls")
        return {
            **{name: after[name] - before[name] for name in counted},
            "state_bytes": self._size.state_bytes,
            "wall_ms": self.clock.elapsed_ms(start),
        }

    def _break(self, error: Exception, op: str, reason: str | None = None) -> None:
        if self._broken is None:
            self._broken = ContractError(
                _code(error), f"{op} failed; only status and shutdown are accepted now"
            )
            self._reasons.append(reason or f"{op} failed with {_name(error)}")

    def _measure(self, place: str, what: str | None = None) -> str:
        """지금의 state digest. 여는 중의 첫 값과 status의 것 말고는 모두 여기서 잰다.

        재지 못하면 바뀌었는지 모르는 state라 세션을 끝낸다. `place`는 재는 때이고, `what`은 그때
        다르면 그것이 바꾼 것인 일이다.
        """
        try:
            return self.adapter.state_digest()
        except Exception as error:
            reason = f"the state could not be checked {place} ({_name(error)})"
            unchecked = ContractError(INTERNAL, reason)
            self._break(unchecked, what or f"the check {place}", reason)
            raise unchecked from error

    def _accept(self, digest: str, place: str, what: str | None = None, **fields) -> None:
        """잰 값을 마지막 값으로 둔다. 앞의 값이 지금의 것이어야 하는데 다르면 STATE_MUTATED다."""
        if self._current and digest != self._digest:
            raise self._mutated(digest, place, what, **fields)
        self._digest, self._current = digest, True

    def _check_state(self, place: str, what: str | None = None, **fields) -> str:
        """재고, 마지막 값과 견주고, 마지막 값으로 둔다."""
        self._accept(self._measure(place, what), place, what, **fields)
        return self._digest

    def _mutated(self, digest: str, place: str, what: str | None, **fields) -> ContractError:
        """세션을 끝낸 다음에 이벤트를 쓴다: 쓰지 못해도 끝난 세션이다."""
        self._digest, self._current = digest, False  # 같은 변화를 구간을 닫을 때 다시 알리지 않는다
        message = f"{what} changed the state" if what else f"the state had changed {place}"
        error = ContractError(STATE_MUTATED, message)
        self._break(error, what or f"the check {place}")
        self._event("state-mutated", state_digest=digest, **fields)
        return error

    def _unchanged(self, what: str, call: Callable[[], object]) -> object:
        """모델 없이 state를 읽기만 하는 군의 호출(save, diff, store의 조회). 예외로 끝났어도 뒤의 digest가
        앞선다."""
        try:
            return self._without_model(what, call)
        finally:
            if self._broken is None:
                self._check_state(f"after {what}", what)

    def _heard(self, call: Callable[[], object]) -> object:
        """모델 연산의 창 밖에서 부르는 군의 호출. 그 안에서 거부된 것이 있으면 군이 예외를 삼켰어도
        거부로 끝난다."""
        refused = self.meter.refused
        result = call()
        self.meter.check_refused(refused)
        return result

    def _drain_records(self, method: str) -> None:
        """군의 기록을 모델 연산 창 밖에서 받고, 어긋나면 세션을 끝낸다."""
        def write() -> None:
            found = self.adapter.drain_records()
            if not isinstance(found, Sequence) or isinstance(found, (str, bytes, bytearray)):
                raise FormatError("drain_records must return a sequence of objects")
            for row in found:
                if self._compact_attempts is None:
                    self.recorder.append_optional(MODEL_RECORDS_NAME, row)
                else:
                    self._compact_attempts.append(row)

        try:
            self._heard(write)
        except Exception as error:
            reason = f"drain_records after {method} failed with {_name(error)}"
            failed = ContractError(INTERNAL, reason)
            self._break(failed, method, reason)
            self._spoil(reason)
            raise failed from error

    @contextmanager
    def _record_after(self, method: str) -> Iterator[None]:
        """앞의 실패는 응답으로 올리고 기록의 실패도 run에 남긴다."""
        try:
            yield
        except BaseException:
            with suppress(ContractError):
                self._drain_records(method)
            raise
        else:
            self._drain_records(method)

    def _without_model(self, method: str, call: Callable[[], object]) -> object:
        with self._record_after(method):
            try:
                return self._heard(call)
            except ContractError as error:
                # Store lookups also serve as preflight for moves and leave no event.
                if method != "store":
                    self._group_failed(method, error)
                raise

    def _group_failed(self, method: str, error: ContractError) -> None:
        if error.code == BUDGET_EXCEEDED or self.meter.exceeded:
            return
        where = method if method == self._op else f"{self._op} ({method})"
        interrupted = (
            self._compact_attempts
            and self._compact_attempts[-1].get("outcome") == "interrupted"
        )
        detail = "compact generation was interrupted" if interrupted else public_error_reason(error.message)
        reason = f"{where}: {detail}"[:240]
        with suppress(OSError):
            self._event("group-failed", error_code=error.code, reason=reason)

    @contextmanager
    def _group_call(self, method: str) -> Iterator[None]:
        """모델과 계량기를 쓸 수 있는 군의 호출을 감싼다: 모델 연산의 창을 열고, 끝난 자리에서 열린
        autograd 블록과 계량기 태그를 본다. 창을 닫은 뒤 다음 digest에 앞서 군의 기록을 받는다.

        블록이 열려 있으면 닫고 세션을 끝낸다. 호출이 낸 예외보다 이것이 앞선다. state를 바꾸는 호출이
        예산에 끊겼으면 어디까지 바꿨는지 모르므로 run을 버릴 까닭으로 남긴다.
        """
        feeds = method not in ("ask", "fork_probe")
        if feeds and not self._feed_ended:
            self._current = False
        close_open_block = self.backend.watch_blocks()
        with self._record_after(method):
            failure: Exception | None = None
            try:
                with self.meter.window():
                    yield
            except Exception as error:
                failure = error
            opened = None
            if close_open_block():
                opened = "an autograd block"
            elif self.meter.open_tags:
                opened = "a meter tag"
            if opened:
                reason = f"the group call {method} in {self._op} ended with {opened} open"
                left_open = ContractError(INTERNAL, reason)
                self._break(left_open, self._op, reason)
                raise left_open from failure
            if failure is not None:
                if feeds and _code(failure) == BUDGET_EXCEEDED:
                    self._spoil(f"the group call {method} in {self._op} was cut by the budget")
                elif (
                    method != "ask" and isinstance(failure, ContractError)
                    and self._compact_attempts is None
                ):
                    self._group_failed(method, failure)
                raise failure

    @contextmanager
    def _record_compaction(self, method: str, source: SourceUpdate | None) -> Iterator[None]:
        if not self._compact:
            yield
            return
        line = source.line if source is not None else {}
        origin = {key: line[key] for key in ("root_id", "replaces") if key in line}
        if method == "replace_source":
            origin["text"] = line["text"]
        attempts: list[Mapping] = []
        before = len(self.meter.rows)

        def write(error: str | None) -> None:
            record = {
                "kind": COMPACT_RECORD, "version": 2, "method": method, "tier": self.tier,
                "source": origin, "row_start": before, "row_stop": len(self.meter.rows),
                "error": error, "attempts": attempts,
            }
            if method == "end_feed":
                marker = {
                    "derived_sha256": sha256_hex(json_bytes(record)), "reason": method,
                    "count": int(error is None and self._segment is not None),
                }
                if error is not None:
                    marker["error_code"] = error
                self._event(
                    "compact-end-feed", **marker,
                )
            else:
                marker = {
                    "derived_sha256": sha256_hex(json_bytes(record)), "reason": method,
                }
                if error is not None:
                    marker["error_code"] = error
                self._event("compact-operation", **marker)
            self.recorder.append_optional(DERIVED_NAME, record)

        self._compact_attempts = attempts
        try:
            yield
        except Exception as error:
            if isinstance(error, ContractError):
                self._group_failed(method, error)
            with suppress(ContractError, OSError):
                write(_code(error))
            raise
        else:
            write(None)
        finally:
            self._compact_attempts = None

    @contextmanager
    def _state_call(
        self, method: str, source: SourceUpdate | None = None,
    ) -> Iterator[Callable[[StateChange], None]]:
        """Validate generated texts before publishing the source update and its outputs."""
        before = len(self.meter.rows)
        changes: list[StateChange] = []
        with self._record_compaction(method, source):
            with self.recorder.capture_generations() as raw, self._group_call(method):
                yield changes.append
            change, = changes
            made = change.made
            if type(made) is not tuple:
                raise ContractError(INTERNAL, "made texts must be a tuple")
            new_piece = source.piece if source is not None else None
            new_root = new_piece.root_id if new_piece is not None else None
            pending = self._check_made(made, self.meter.rows[before:], raw, new_root) if made else []
            if source is not None:
                self.ledger.publish(source)
            for row, roots in pending:
                self.recorder.append_optional(DERIVED_NAME, row)
                self._made_count = row["index"]
                self._made_indices[row["text_sha256"], roots] = row["index"]
                if "publication" in row:
                    self._made_publications[row["publication"]] = row["index"]

    def _check_made(
        self, made: Sequence[GeneratedText], rows: Sequence[Mapping], raw: Mapping[int, Mapping],
        new_root: str | None,
    ) -> list[tuple[dict, tuple[str, ...]]]:
        calls = [
            row["call_index"] for row in rows
            if row["row_type"] == "call" and row["call_kind"] == "generate" and not row["probe"]
        ]
        pending = []
        used: set[int] = set()
        publications = set()
        for part in made:
            if not isinstance(part, GeneratedText):
                raise ContractError(INTERNAL, "a made text must be a GeneratedText")
            root_ids = part.root_ids
            if type(root_ids) is not tuple:
                raise ContractError(INTERNAL, "a made text's root_ids must be a tuple")
            roots = tuple(root_ids)
            number = part.generation_index
            if type(number) is not int or not 1 <= number <= len(calls):
                raise ContractError(INTERNAL, "a made text must name a generation in this call")
            call_index = calls[number - 1]
            text = raw.get(call_index, {}).get("text")
            if call_index in used or not isinstance(text, str):
                raise ContractError(INTERNAL, "a made text must have its own recorded generation")
            used.add(call_index)
            try:
                trimmed = trim_generated_text(text, part.trim)
            except FormatError as error:
                raise ContractError(INTERNAL, error.message) from None
            if part.text != trimmed:
                raise ContractError(INTERNAL, "a made text differs from the generation")
            if any(
                not isinstance(root, str) or (root != new_root and not self.ledger.is_known(root))
                for root in roots
            ):
                raise ContractError(INTERNAL, "a made text refers to a piece not yet received")
            row = {
                "kind": "made", "index": self._made_count + len(pending) + 1,
                "tier": self.tier, "call_index": call_index, "trim": part.trim,
                "root_ids": list(roots), "text": trimmed,
                "text_sha256": sha256_hex(trimmed.encode()),
            }
            if self._compact:
                publication = getattr(part, "publication", None)
                if (
                    not isinstance(publication, str) or not re.fullmatch(PUBLICATION_PATTERN, publication)
                    or publication in self._made_publications or publication in publications
                ):
                    raise ContractError(INTERNAL, "a summary needs its own publication reference")
                publications.add(publication)
                row["publication"] = publication
            pending.append((row, roots))
        return pending

    def _record_context(
        self, answer: Answer, item_id: str, ask_index: int, request_sha256: str,
        diagnostic: tuple[DiagnosticPart, ...] | None,
    ) -> None:
        context = answer.context
        if diagnostic is not None:
            if context != diagnostic:
                raise ContractError(INTERNAL, "the answer did not use its verified diagnostic context")
            self.recorder.append_optional(DERIVED_NAME, {
                "kind": "context", "item_id": item_id, "tier": self.tier, "ask_index": ask_index,
                "question_request_sha256": request_sha256,
                "parts": [part.reference() for part in diagnostic],
            })
            return
        if context is None:
            return
        if type(context) is not tuple:
            raise ContractError(INTERNAL, "the answer context must be a tuple")
        parts = []
        for part in context:
            if isinstance(part, SourcePiece):
                try:
                    root = root_id(part.piece_id, part.text)
                except FormatError as error:
                    raise ContractError(INTERNAL, error.message) from None
                if part.root_id != root or not self.ledger.is_known(root):
                    raise ContractError(INTERNAL, "the context refers to a piece not received")
                parts.append({"piece": root})
            elif isinstance(part, GeneratedText):
                text, roots = part.text, part.root_ids
                if type(text) is not str or type(roots) is not tuple:
                    raise ContractError(INTERNAL, "a made text in the context needs text and tuple roots")
                key = sha256_hex(text.encode()), roots
                if self._compact:
                    index = self._made_publications.get(getattr(part, "publication", None))
                else:
                    index = self._made_indices.get(key)
                if index is None:
                    raise ContractError(INTERNAL, "the context refers to an unrecorded made text")
                parts.append({"made": index})
            else:
                raise ContractError(INTERNAL, "an invalid part of the context")
        self.recorder.append_optional(DERIVED_NAME, {
            "kind": "context", "item_id": item_id, "tier": self.tier,
            "ask_index": ask_index, "parts": parts,
            **({
                "compact": True, "question_request_sha256": request_sha256,
                "row_stop": len(self.meter.rows),
            } if self._compact else {}),
        })

    # --- 투입 -------------------------------------------------------------------------

    def _next_place(self) -> int:
        """닫힌 투입을 다시 여는 요청이 향하는 칸."""
        if self.config.world is None:
            return self._place
        if self._place + 1 == len(self.config.tiers):
            raise ContractError(FEED_CLOSED, "the last tier has been fed")
        return self._place + 1

    def _open_feed(self, place: int) -> None:
        """그 칸의 투입 구간이 없으면 연다. 열린 과제 구간과 끊긴 Sleep의 구간은 닫는다.

        군을 부르고 source ledger에 줄을 쓰기 앞에 부른다. 이미 열려 있으면, 마지막으로 잰 digest가 지금의
        것일 때만 재어 견준다. 조각을 넣은 뒤로는 견줄 값이 없어 재지 않는다.
        """
        if self._segment == "feed":
            if self._current:
                self._check_state("in the open feed")
            return
        self._leave_segment()
        if self.state is State.FEED_CLOSED and place == self._place:
            # 세계 없는 세션이 같은 칸에 더 넣거나, 과제 뒤에 철회·교체·복원·store의 이동을 한다
            self.clock.reopen_feed()
        self._place = place
        self._open_segment("feed")

    def _leave_segment(self) -> None:
        """다른 구간을 열려고 열린 과제, 투입, Sleep 구간을 닫는다. 그것으로 상한을 넘겼으면 멈춘다.

        Sleep 구간이 열린 채 요청이 오는 것은 군이 예산의 코드를 스스로 올려 세션이 이어진 때뿐이다.
        """
        if self._segment == "task":
            self._close_task()
        elif self._segment in ("feed", "sleep"):
            self._close_open_feed()
        # 과제 구간의 시간은 답마다 이미 견줬고 요청을 받을 때도 봤다. 세는 규칙이 바뀌어도 넘긴 run에
        # 투입이 붙지 않게 남겨 둔다.
        self.meter.raise_if_exceeded()

    def _open_segment(self, name: str) -> None:
        """지금 칸의 투입이나 Sleep 구간을 연다. 연 뒤에 재는 digest가 마지막 값과 같아야 한다."""
        self.clock.open(name, self.tier)
        self._segment = name
        self._worked = True
        self._event(
            "segment-open", segment=name, state_digest=self._check_state(f"before the {name}")
        )

    def _close_feed(self, event: str | None = None) -> str:
        """열린 투입이나 Sleep 구간을 닫고 그때의 digest를 돌려준다. 마지막 값과 견주는 것은 부른 쪽이다.

        `event`는 구간을 닫는 이벤트 앞에 둘, 그 구간에서 끝난 일의 이벤트다.
        """
        name = self._segment
        row = self.meter.close_segment()
        self._segment = None
        digest = self._measure(f"at the end of the {name}")
        now = {"segment": name, "state_bytes": self._size.state_bytes, "state_digest": digest}
        if event is not None:
            self._event(event, **now)
        self._event("segment-close", count=row["n_inputs"], **now)
        return digest

    def _close_open_feed(self) -> None:
        """end_feed 없이 투입이나 Sleep 구간을 닫는다. 마지막 digest가 지금의 것이면 견주고, 아니면
        받아들인다."""
        place = f"at the end of the {self._segment}"
        self._accept(self._close_feed(), place)

    def _experience_add(self, payload: Mapping) -> dict:
        roots, new = [], {}
        for record in payload["pieces"]:
            other = record["kind"] in RENDERINGS and record["kind"] != self.config.rendering
            if self.config.world is not None and other:
                raise FormatError(f"this run is fed with {self.config.rendering} pieces")
            roots.append(root_id(record.get("piece_id"), record["text"]))
            if roots[-1] not in self.ledger:
                new.setdefault(roots[-1], record)
        place = self._place
        if self.state is State.FEED_CLOSED:
            place = self._next_place()
            if not new:
                raise FormatError("no new piece: a tier without one is opened with end_feed")
        tier = self.config.tiers[place]
        count = self.ledger.received + sum(not self.ledger.is_known(root) for root in new)
        if tier.pieces is not None and count > tier.pieces:
            raise FormatError(f"{count} pieces go over the {tier.pieces} of the tier {tier.name}")
        live = len(self.ledger) + len(new)
        if tier.pieces is not None and live > tier.pieces:
            # 교체로 빠진 옛 조각은 이미 받은 것이라 위의 셈에 걸리지 않는다
            raise FormatError(
                f"{live} live pieces go over the {tier.pieces} of the tier {tier.name}"
            )
        traces: dict[str, Mapping | None] = {}
        if new:
            self._changing, self._feed_ended = True, False
            self._open_feed(place)
        for root, record in new.items():
            source = self.ledger.prepare_add(record)
            piece = source.piece
            assert piece is not None
            with self.meter.feeding(piece.root_id, piece.piece_id):
                with self._state_call("feed_piece", source) as record:
                    change = self.adapter.feed_piece(piece)
                    record(change)
                self._size, traces[root] = change.size, change.trace
                self.meter.state(change.size)
        return {
            "pieces": [{"root_id": root, "trace": traces.pop(root, None)} for root in roots],
            "state_size": self._size.to_record(),
        }

    def _end_feed(self, payload: Mapping) -> dict:
        place = self._place
        if self.state is State.FEED_CLOSED:
            place = self._next_place()
            if place == self._place:
                raise ContractError(FEED_CLOSED, "a session without a world has no next tier")
        tier, received = self.config.tiers[place], self.ledger.received
        if tier.pieces is not None and received != tier.pieces:
            raise FormatError(
                f"the tier {tier.name} is fed with {tier.pieces} pieces, not {received}"
            )
        self._changing = True
        # 앞선 end_feed 뒤에 넣은 것이 없으면(빈 다음 칸, 투입을 끝낸 저장본의 복원 뒤) state는
        # 그대로여야 한다
        ended = self._feed_ended
        # 투입을 끝낸 저장본의 복원 뒤면 새로 열 구간이 없다. 복원한 투입 구간이 열려 있거나, 앞 프로세스의
        # 투입이라 구간이 없다(그러면 모델 연산은 거부된다)
        restored = ended and self.state is State.FEED_OPEN
        alone = restored and self._segment is None
        if not restored:
            self._open_feed(place)
        if ended:
            self._check_state("before end_feed")
        with self._state_call("end_feed") as record:
            change = self._heard(self.adapter.end_feed)  # 구간이 열려 있으면 거부될 것이 없다
            record(change)
        if alone:
            digest = self._measure("after end_feed")
        else:
            self._size = change.size
            self._note_size()
            digest = self._close_feed()
            self._feed_ended = True
        if ended and digest != self._digest:
            reason = "end_feed changed a state that was fed to the end"
            changed = ContractError(INTERNAL, reason)
            self._break(changed, "end_feed", reason)
            raise changed
        self._accept(digest, "after end_feed")
        self.meter.raise_if_exceeded()
        return {
            "state_digest": self._digest,
            "state_size": self._size.to_record(),
            "trace": change.trace,
        }

    # --- 철회와 교체 --------------------------------------------------------------------

    def _source_retract(self, payload: Mapping) -> dict:
        old = payload["root_id"]
        source = self.ledger.prepare_retract(old)
        self._changing, self._feed_ended = True, False
        self._open_feed(self._place)
        with self._state_call("retract_source", source) as record:
            change = self.adapter.retract_source(old, source.remaining)
            record(change)
        return self._rebuilt("source_retract", change, old)

    def _source_replace(self, payload: Mapping) -> dict:
        old, text = payload["root_id"], payload["text"]
        source = self.ledger.prepare_replace(old, text)
        piece = source.piece
        assert piece is not None
        self._changing, self._feed_ended = True, False
        self._open_feed(self._place)
        with self._state_call("replace_source", source) as record:
            change = self.adapter.replace_source(old, piece, source.remaining)
            record(change)
        return {"root_id": piece.root_id, **self._rebuilt("source_replace", change, old)}

    def _rebuilt(self, op: str, change: StateChange, old: str) -> dict:
        """다시 만든 state를 이벤트와 state 행으로 남긴다. 상한을 넘겼으면 여기서 멈춘다."""
        self._size = change.size
        self._check_state(f"after {op}")
        self._event(
            "rebuild", rebuild=True, reason=op, segment="feed", root_id=old,
            count=len(self.ledger), state_bytes=self._size.state_bytes, state_digest=self._digest,
        )  # fmt: skip
        self.meter.state(self._size)
        return {
            "retracted_root_id": old,
            "pieces": len(self.ledger),
            "state_digest": self._digest,
            "state_size": self._size.to_record(),
            "trace": change.trace,
        }

    # --- Sleep과 store ------------------------------------------------------------------

    def _sleep(self, payload: Mapping) -> dict:
        """같은 칸의 `sleep` 구간에서 군의 Sleep을 한 번 부른다. 무엇을 했는지는 따지지 않는다."""
        self._changing, self._feed_ended = True, False
        self._leave_segment()
        if self.state is State.FEED_CLOSED:
            self.clock.reopen_feed()
        self._open_segment("sleep")
        self._rearranged = True
        with self._state_call("sleep") as record:
            change = self.adapter.sleep()
            record(change)
        self._size = change.size
        self._note_size()
        self._accept(self._close_feed("slept"), "after the sleep")
        self.meter.raise_if_exceeded()
        return {
            "state_digest": self._digest,
            "state_size": self._size.to_record(),
            "trace": change.trace,
        }

    def _store(self, payload: Mapping) -> dict:
        """조회는 `diff`처럼 읽기만 한다. 이동은 투입 구간 안의 state 변경이다."""
        action, item_id = payload["action"], payload.get("item_id")
        if action in STORE_READS:
            return self._store_reply(self._read_store(action, item_id), None)
        self._read_store("show", item_id)  # 없는 항목이면 아무것도 바뀌기 앞에 여기서 끝난다
        self._changing, self._feed_ended = True, False
        self._open_feed(self._place)
        self._rearranged = True
        with self._state_call("store") as record:
            items, change = self.adapter.store(action, item_id)
            record(change)
        self._size = change.size
        self._check_state("after store")  # 층의 자리가 digest에 드는지는 군이 정한다
        self._event(
            "stored", action=action, item_id=item_id, segment="feed",
            state_bytes=self._size.state_bytes, state_digest=self._digest,
        )  # fmt: skip
        self.meter.state(self._size)
        return self._store_reply(items, change.trace)

    def _read_store(self, action: str, item_id: str | None) -> Sequence[Mapping]:
        """군의 조회. 모델 연산의 창 밖이고 장부에 남는 것이 없다. 군이 함께 준 크기는 쓰지 않는다."""
        self._check_state("before store")
        read = partial(self.adapter.store, action, item_id)
        items, _ = self._unchanged("store", read)
        return items

    def _store_reply(self, items: Sequence[Mapping], trace: Mapping | None) -> dict:
        return {"items": list(items), "state_size": self._size.to_record(), "trace": trace}

    # --- 저장과 복원 --------------------------------------------------------------------

    def _cursor(self) -> dict:
        """세션이 어디까지 왔는가. state digest와 함께 저장본이 지금의 것인지를 정한다."""
        return {
            "tier": self.tier,
            "received_pieces": self.ledger.received,
            "feed_ended": self._feed_ended,
            "source_ledger_lines": self.ledger.lines,
        }

    def _bundle_origin(self, model: Mapping) -> dict:
        """bundle manifest에서 run 하나에 하나뿐인 것. `model`은 run manifest의 것이다.

        checkpoint의 key는 checkpoint가 있을 때만 있다.
        """
        digest = self._checkpoint_sha256
        return {
            **({} if digest is None else {"checkpoint_sha256": digest}),
            "base_model_revision": model["revision"],
            "base_model_files": dict(model["files"]),
            "tokenizer_revision": model["tokenizer_sha256"],
            "replay_recipe": {
                "group": self.spec.group,
                "arm": self.spec.arm,
                "arm_manifest_sha256": self.arm_manifest_sha256,
                "device": self.backend.spec.device,
                "rendering": self.config.rendering,
                "tiers": [
                    {"tier": tier.name, "pieces": tier.pieces} for tier in self.config.tiers
                ],
            },
        }

    def _check_origin(self, bundle: Bundle) -> None:
        """그 저장본을 이 세션의 기반과 checkpoint와 arm과 칸에서 쓸 수 있는가.

        checkpoint의 key가 없는 저장본은 checkpoint 없이 만든 것이다.
        """
        own = {"checkpoint_sha256": None, **self._origin}
        different = [name for name, value in own.items() if bundle.record.get(name) != value]
        if different == ["replay_recipe"]:
            raise FormatError("the snapshot is of another arm, device or list of tiers")
        # 글은 코드에 그대로 둔다: 종료 gate가 거부의 단계를 이 글로 가른다
        if different == ["checkpoint_sha256"]:
            raise ContractError(REVISION_MISMATCH, "the snapshot is of another checkpoint")
        if different:
            raise ContractError(REVISION_MISMATCH, "the snapshot is of another base model")

    def _check_source(self, bundle: Bundle) -> None:
        """그 저장본이 이 run의 것이고, 원천 장부를 그 줄까지 재생한 것과 맞는가."""
        saved = bundle.record
        if saved["run_id"] != self.clock.run_id:
            raise ContractError(LEDGER_MISMATCH, "the snapshot is of another run")
        pieces = self.ledger.replay(saved["source_ledger_lines"])
        if pieces != (saved["source_root_ids"], saved["received_pieces"]):
            raise ContractError(LEDGER_MISMATCH, "the source ledger gives other pieces there")

    def _write_bundle(self, name: str | None) -> Bundle:
        """이 run의 저장본 하나를 저장하고 기억한다. state를 바꾼 save는 게시하지 않는다."""
        self._check_sources()
        self.ledger.sync()
        digest = self._check_state("before save")
        record = {
            "run_id": self.clock.run_id,
            "created_at": self._utc_now(),
            "parent_versions": [self._bundle.record["artifact_id"]] if self._bundle else [],
            "source_root_ids": [piece.root_id for piece in self.ledger.pieces],
            **self._origin,
            "state_digest": digest,
            "state_size": self._size.to_record(),
            **self._cursor(),
        }

        model_records_pos = 0

        def write(folder: Path) -> None:
            nonlocal model_records_pos
            self._unchanged("save", lambda: self.adapter.save(folder))
            model_records_pos = self.recorder.model_records_pos()

        try:
            self._bundle = bundle = self.store.commit(name, write, record)
        except UnfinishedSave as error:
            self._spoil(error.message)
            raise
        self._saved[bundle.name], self._rearranged = bundle.sha256, False
        self._event(
            "save", snapshot=bundle.name, bundle_sha256=bundle.sha256,
            state_digest=digest, state_bytes=self._size.state_bytes,
        )  # fmt: skip
        self._compact_checkpoint("save", bundle)
        self._bundle_model_records_pos = model_records_pos
        return bundle

    def _save(self, payload: Mapping) -> dict:
        bundle = self._write_bundle(payload.get("snapshot"))
        return {
            "snapshot": bundle.name,
            "state_digest": bundle.record["state_digest"],
            "bundle_sha256": bundle.sha256,
        }

    def _compact_checkpoint(self, action: str, bundle: Bundle) -> None:
        if self._compact:
            self.recorder.append_optional(DERIVED_NAME, {
                "kind": COMPACT_CHECKPOINT, "action": action, "bundle_sha256": bundle.sha256,
            })

    def _restore(self, payload: Mapping) -> dict:
        waiting = self._waiting
        bundle = self.store.read(payload.get("snapshot", waiting and waiting.name))
        saved = bundle.record
        if waiting is not None and bundle.sha256 != waiting.sha256:
            raise FormatError(f"this run goes on from the snapshot {waiting.name}")
        self._check_origin(bundle)
        if waiting is None and saved["tier"] != self.tier:
            raise FormatError(f"a run in the tier {self.tier} does not go back to {saved['tier']}")
        self._check_source(bundle)
        self._check_sources()
        if self._saved.get(bundle.name) != bundle.sha256:
            raise ContractError(
                LEDGER_MISMATCH, "the snapshot is not the one this run saved last under that name"
            )
        # 여기까지는 아무것도 바꾸지 않았다. 거부된 요청의 앞뒤가 같다
        in_prep = not self._worked
        self._changing = True
        if not in_prep:
            self._open_feed(self._place)
        elif waiting is None:
            self._open_prep()
        self._current = False
        try:
            change = self._without_model("restore", lambda: self.adapter.restore(bundle.folder))
        except Exception as error:  # 어디까지 되돌렸는지 모른다. 예산의 코드여도 같다
            self._break(error, "restore")
            raise
        digest = self._check_state("after restore")
        if digest != saved["state_digest"]:
            raise ContractError(INTERNAL, "the restored state is not the saved one")
        self.ledger.rewind(saved["source_ledger_lines"])
        if waiting is None and (self._bundle is None or self._bundle.sha256 != bundle.sha256):
            # An older snapshot has no recorded position in the bundle format.
            self._bundle_model_records_pos = 0
        self._bundle, self._size = bundle, change.size
        self._place = [tier.name for tier in self.config.tiers].index(saved["tier"])
        self._waiting, self._feed_ended, self._rearranged = None, saved["feed_ended"], False
        self.recorder.release()  # 이은 run이면 여기서부터 run 폴더에 쓴다
        self._event(
            "restore", segment=self._segment, snapshot=bundle.name, bundle_sha256=bundle.sha256,
            count=len(self.ledger), state_bytes=self._size.state_bytes, state_digest=digest,
        )  # fmt: skip
        self._compact_checkpoint("restore", bundle)
        if in_prep:
            self._close_prep()
            self.meter.raise_if_exceeded()
        else:
            self.meter.state(self._size)
        return {
            "snapshot": bundle.name,
            "pieces": len(self.ledger),
            "state_digest": digest,
            "state_size": self._size.to_record(),
            "trace": change.trace,
        }

    # --- 과제 -------------------------------------------------------------------------

    def _open_task(self, item_id: str) -> None:
        """`item_id`는 이 구간을 여는 질문(묶음이면 첫 문항)이다. state가 바뀌었으면 군에 가지 않는다."""
        if self._segment == "task":
            return
        self._changing = True  # 여기서 실패하면 열린 구간과 digest가 맞지 않는다
        self.clock.open("task", self.tier)
        self._segment = "task"
        self._worked = True
        self._last_work = self._time.now()
        digest = self._check_state("before the task", item_id=item_id)
        self._event("segment-open", segment="task", state_digest=digest)
        self._changing = False

    def _close_task(self) -> None:
        """마지막 답의 때로 닫는다. 구간을 연 뒤로 state가 바뀌었으면 STATE_MUTATED."""
        with self._time.at(self._last_work):
            row = self.meter.close_segment()
        self._segment = None
        digest = self._measure("at the end of the task")
        self._event(
            "segment-close", segment="task", count=row["n_inputs"], state_digest=digest
        )
        self.recorder.write_predictions()
        self._accept(digest, "at the end of the task", "a question")

    def _ask(self, payload: Mapping) -> dict:
        question = {name: value for name, value in payload.items() if name != "mode"}
        return self._answer_all([question], payload["mode"])[0]

    def _task_batch(self, payload: Mapping) -> dict:
        questions = payload["questions"]
        answers = self._answer_all(questions, payload["mode"])
        return {
            "answers": [
                {"item_id": question["item_id"], **answer}
                for question, answer in zip(questions, answers, strict=True)
            ]
        }

    def _questions(self, records: list[Mapping], mode: str) -> list[Question]:
        """요청의 문항. 봉인된 읽기 방식과 다르면 아무것도 하기 앞에 거부한다."""
        if mode != (self.config.readout_mode or mode):
            raise FormatError(f"this run is sealed to the readout mode {self.config.readout_mode}")
        form = "gen" if mode == "gen" else "choice"
        return [Question.from_record(record, form) for record in records]

    def _answer_all(self, records: list[Mapping], mode: str) -> list[dict]:
        questions = self._questions(records, mode)
        self._open_task(questions[0].item_id)
        answers = []
        for question in questions:
            if answers:  # 첫 문항은 요청을 받을 때 봤다
                self.check_running()
            answers.append(self._answer(question, mode))
        return answers

    def _answer(self, question: Question, mode: str) -> dict:
        """질문 하나. 군이 하는 모든 호출은 문맥에 문항 id가 있는 동안이다."""
        item_id = question.item_id
        around = ("around a question", "a question")
        # 앞 질문 뒤에 바뀌었으면 이 질문은 군에 가지 않고 세지도 않는다
        self._check_state(*around, item_id=item_id)
        request_sha256 = question_request_sha256(question, mode)
        diagnostic = None
        if self.spec.diagnostic_input is not None:
            row = self.spec.diagnostic_input.row(self.tier, item_id)
            diagnostic = row.live_parts({piece.root_id: piece.text for piece in self.ledger.pieces})
        self._asks[item_id, self.tier] += 1
        ask_index = self._asks[item_id, self.tier]
        if ask_index == 1:  # 앞의 구간이나 앞 프로세스에서 물은 문항은 이미 셌다
            self.clock.current.add_inputs()
        answer: Answer | None = None
        failure: Exception | None = None
        unchecked: Exception | None = None  # 이 질문에서 세션이 끝난 까닭
        observe = getattr(self.backend, "counted_tokens", None)
        counted = None
        with self.meter.using(item_or_piece_id=item_id, ask_index=ask_index):
            try:
                with (observe() if observe is not None else nullcontext()) as counted:
                    with self._group_call("ask"):
                        if diagnostic is not None:
                            self.adapter.set_question_tier(self.tier)
                        answer = self.adapter.ask(question, mode)
            except Exception as error:  # 실패한 질문도 state를 바꾸지 않았는지 본다
                failure = error
            if self._broken is not None:  # autograd 블록을 연 채 끝났다. digest를 잴 까닭이 없다
                unchecked = failure
            else:
                try:
                    digest = self._measure(*around)
                except ContractError as error:
                    unchecked = error
        self._last_work = self._time.now()
        if unchecked is not None:  # 군은 이미 답했다. 물은 것은 남기고 답은 버린다
            self._event("asked", item_id=item_id, request_sha256=request_sha256)
            raise unchecked
        self._event("asked", item_id=item_id, state_digest=digest, request_sha256=request_sha256)
        self._accept(digest, *around, item_id=item_id)
        if failure is None:
            self.meter.raise_if_exceeded()  # 군이 예산의 예외를 삼켰을 때
            try:
                record = _answer_record(question, mode, answer)
                self._record_context(answer, item_id, ask_index, request_sha256, diagnostic)
            except Exception as error:  # 군의 답이 응답의 형식에 맞지 않는다
                failure = error
        if failure is not None:
            if not self.meter.exceeded:  # 상한을 넘긴 질문은 제 이벤트가 있다
                details = (
                    {"reason": public_error_reason(failure.message)}
                    if isinstance(failure, ContractError) else {}
                )
                self._event("ask-failed", item_id=item_id, error_code=_code(failure), **details)
            raise failure
        if record["response_kind"] == "unavailable" and counted is not None:
            self._record_unavailable(item_id, ask_index, record.get("trace"), counted)
        self.recorder.answer(
            item_id, self.tier, record, ask_index=ask_index, state_digest=digest
        )
        return record

    def _record_unavailable(
        self, item_id: str, ask_index: int, trace: Mapping | None,
        counted: Callable[[str], int | None],
    ) -> None:
        """군이 가리킨 글을 backend가 이번 질문에서 셌을 때만 길이의 근거를 남긴다."""
        over = (trace or {}).get("unavailable")
        if not isinstance(over, Mapping):
            return
        text_sha256, reserve = over.get("text_sha256"), over.get("reserve_tokens")
        if not isinstance(text_sha256, str) or type(reserve) is not int or reserve < 0:
            return
        tokens = counted(text_sha256)
        if tokens is not None:
            self._event(
                "unavailable", item_id=item_id, ask_index=ask_index, text_sha256=text_sha256,
                tokens_in=tokens, reserve_tokens=reserve, served_w=self.backend.spec.served_w,
            )  # fmt: skip

    # --- 복사본에 묻기 --------------------------------------------------------------------

    def _fork_probe(self, payload: Mapping) -> dict:
        """열린 구간이 없으면 그때의 구간을 열고, 묻고, 실패했어도 닫는다."""
        questions, mode = self._questions(payload["questions"], payload["mode"]), payload["mode"]
        if self._segment is not None:
            return {"answers": self._probe(questions, mode)}
        if self._feed_ended:
            self._open_task(questions[0].item_id)
        else:
            self._changing = True  # 여기서 실패하면 열린 구간과 digest가 맞지 않는다
            self._open_segment("feed")
            self._changing = False
        try:
            answers = self._probe(questions, mode)
        finally:
            self._changing = True  # 닫다가 실패해도 같다
            if self._segment == "task":
                self._close_task()
                if self.state is State.FEED_OPEN:  # 투입을 끝낸 저장본을 복원한 바로 뒤다
                    self.clock.reopen_feed()
            else:
                self._close_open_feed()
            self._changing = False
        self.meter.raise_if_exceeded()
        return {"answers": answers}

    def _probe(self, questions: Sequence[Question], mode: str) -> list[dict]:
        """열린 구간 안에서 문항마다 군에 묻는다. 앞뒤의 digest를 견주고 `probed` 이벤트 하나를 남긴다."""
        around = ("around a probe", "a probe")
        start = self.clock.mark()
        self._check_state(*around)
        answers: list[dict] = []
        failure: Exception | None = None
        try:
            for question in questions:
                if answers:  # 첫 문항은 요청을 받을 때 봤다
                    self.check_running()
                answers.append(self._probe_one(question, mode))
                self._last_work = self._time.now()
        except Exception as error:  # 실패했어도 state를 바꾸지 않았는지 본다
            failure = error
        digest = None
        if self._broken is None:  # 아니면 autograd 블록을 연 채 끝났다. digest를 잴 까닭이 없다
            try:
                digest = self._measure(*around)
            except ContractError as error:
                failure = error
        self._last_work = self._time.now()
        with self._time.at(self._last_work):
            elapsed = self.clock.elapsed_ms(start)
        measured = {} if digest is None else {"state_digest": digest}
        self._event(
            "probed", segment=self._segment, count=len(answers), elapsed_ms=elapsed, **measured
        )
        if digest is not None:
            self._accept(digest, *around)
        if failure is not None:
            raise failure
        return answers

    def _probe_one(self, question: Question, mode: str) -> dict:
        """문항 하나를 복사본에 묻는다. 물은 횟수와 `n_inputs`는 건드리지 않는다."""
        with self.meter.using(item_or_piece_id=question.item_id, probe=True):
            with self._group_call("fork_probe"):
                given = self.adapter.fork_probe([question], mode)
        self.meter.raise_if_exceeded()  # 군이 예산의 예외를 삼켰을 때
        if len(given) != 1:
            raise ContractError(INTERNAL, f"fork_probe: {len(given)} answers to one question")
        return {"item_id": question.item_id, **_answer_record(question, mode, given[0])}

    # --- 변경 목록 ----------------------------------------------------------------------

    def _diff(self, payload: Mapping) -> dict:
        """군이 준 목록. 모델 연산의 창 밖이고 장부에 남는 것이 없다."""
        self._check_state("before diff")
        return {"changes": self._unchanged("diff", self.adapter.diff)}

    # ------------------------------------------------------------------------------

    def _event(self, name: str, **fields) -> None:
        self.recorder.event(name, tier=self.tier, **fields)

    def _budget_exceeded(self, items: Sequence[str]) -> None:
        fields = {"reason": ", ".join(items)}
        if self._compact_attempts is not None:
            fields.update(tier=self.tier, segment=self._segment, count=len(self.meter.rows))
        self.recorder.event("budget-exceeded", **fields)
