# 실험 기록 (practical 브랜치)

## 1. 하이브리드 검색

### 문제

- 벡터 검색은 짧은 키워드 질의에 약할 것으로 보였다.
- 출발점이 된 v1 README의 0.486은 질의 "문맥 교환 비용"과 **글 9(기계식 키보드)의 제목만** 비교한 점수다. "키보드"를 검색해서 글 9가 걸러진 사례가 아니다. 질의 "키보드"로는 글 9가 1위이고 코사인 0.603이다.

### 가설

짧은 키워드 질의에서 벡터 검색이 약하므로 BM25를 섞으면 개선된다.

### 방법

- 골든셋 20개 (`eval/golden.json`): normal 7, short_keyword 6, paraphrase 3, no_answer 4
- 검색 대상: 시드 글(post_id 1~30)과 그 청크만. 31번 이후 글은 BM25 색인과 벡터 후보 모두에서 제외 (`eval/run_eval.py`의 `EVAL_MAX_POST_ID = 30`)
- LLM 생성 없이 검색과 거절 판단만 측정. 실행: `python -m eval.run_eval`
- RRF: `K = 60`, 벡터 후보 10개 + BM25 후보 10개

| 설정 | 검색 | 거절 규칙 (top 3 중 하나라도 만족하면 통과) |
|---|---|---|
| `vector` | 벡터 단독 (`rag.search`) | 코사인 ≥ 0.5 |
| `bm25_ws`, `bm25_bigram` | BM25 단독 | 질의 토큰 일치 비율 ≥ 0.5 |
| `hybrid_ws`, `hybrid_bigram`, `hybrid_kiwi` | RRF | 코사인 ≥ 0.5 또는 일치 비율 ≥ 0.5 |
| `hybrid_bigram_strict` | RRF | 코사인 ≥ 0.5 |

- MRR은 top 3 안에서 계산하고, 거절한 질문은 0점
- `rank_hit@3`: 거절 판단을 빼고 순위만 본 hit@3

### 결과

**가설 기각.** 순위 기준(`rank_hit@3`)은 벡터 단독이 이미 1.0이라 BM25가 올릴 여지가 없었다.

실행 2026-12-16 11:41 (`eval/results/*_20261216_1141.json`)

| 설정 | hit@3 | MRR | refusal_acc | false_refusal | rank_hit@3 | hit@3_normal | hit@3_short_keyword | hit@3_paraphrase | latency_ms |
|---|---|---|---|---|---|---|---|---|---|
| vector | 0.875 | 0.875 | 0.75 | 2 | 1.0 | 1.0 | 1.0 | 0.333 | 41.815 |
| bm25_ws | 0.562 | 0.562 | 1.0 | 7 | 0.875 | 0.429 | 1.0 | 0.0 | 0.07 |
| bm25_bigram | 0.688 | 0.688 | 1.0 | 5 | 0.875 | 0.714 | 1.0 | 0.0 | 0.15 |
| hybrid_ws | 0.875 | 0.844 | 0.75 | 2 | 1.0 | 1.0 | 1.0 | 0.333 | 36.11 |
| hybrid_bigram | 0.875 | 0.844 | 0.75 | 2 | 1.0 | 1.0 | 1.0 | 0.333 | 30.49 |
| hybrid_bigram_strict | 0.875 | 0.844 | 0.75 | 2 | 1.0 | 1.0 | 1.0 | 0.333 | 33.4 |
| hybrid_kiwi | 0.875 | 0.844 | 0.5 | 2 | 1.0 | 1.0 | 1.0 | 0.333 | 29.395 |

### 발견: 진짜 병목은 거절 기준

벡터 단독의 1위 코사인 점수 (20개 전체):

| id | type | should_answer | 1위 글 | 1위 코사인 | 결과 |
|---|---|---|---|---|---|
| q01 | normal | true | 1 | 0.6572 | 정답 |
| q02 | normal | true | 4 | 0.7872 | 정답 |
| q03 | normal | true | 22 | 0.7417 | 정답 |
| q04 | normal | true | 29 | 0.6969 | 정답 |
| q05 | normal | true | 24 | 0.7779 | 정답 |
| q06 | normal | true | 7 | 0.5925 | 정답 |
| q07 | normal | true | 5 | 0.6742 | 정답 |
| q08 | short_keyword | true | 9 | 0.6026 | 정답 |
| q09 | short_keyword | true | 3 | 0.5903 | 정답 |
| q10 | short_keyword | true | 14 | 0.5535 | 정답 |
| q11 | short_keyword | true | 20 | 0.5908 | 정답 |
| q12 | short_keyword | true | 12 | 0.6538 | 정답 |
| q13 | short_keyword | true | 23 | 0.7400 | 정답 |
| q14 | paraphrase | true | 2 | 0.6129 | 정답 |
| q15 | paraphrase | true | 26 | 0.4622 | 오답 (거절) |
| q16 | paraphrase | true | 27 | 0.4593 | 오답 (거절) |
| q17 | no_answer | false | 2 | 0.4564 | 정답 |
| q18 | no_answer | false | 2 | 0.5123 | 오답 (통과) |
| q19 | no_answer | false | 11 | 0.4766 | 정답 |
| q20 | no_answer | false | 23 | 0.4271 | 정답 |

- 답이 있는 질문의 **최저** 점수: **0.4593** (q16)
- 답이 없는 질문의 **최고** 점수: **0.5123** (q18)

두 분포가 0.459~0.512 구간에서 겹친다. 답이 없는 q18(0.512)과 q19(0.477)가 답이 있는 q15(0.462), q16(0.459)보다 높아서, 코사인 기준값 하나로는 모두 맞힐 수 없다. 기준값(0.5)은 바꾸지 않았다.

### 분석

- **short_keyword:** 모든 설정이 1.0. 벡터 단독도 6개 모두 맞혔다.
- **MRR:** 하이브리드는 q14의 정답이 1위에서 2위로 밀려 0.875 → 0.844.
- **거절 규칙:** `hybrid_bigram`과 `hybrid_bigram_strict`의 결과가 같다. q15, q16은 글과 겹치는 단어가 거의 없어 BM25 규칙으로도 살리지 못했다.
- **kiwi 실패:** 흔한 어간이 남아 q19(리액트 상태 관리)가 글 11과 '관리', '어떻', '하'가 겹쳤고, 일치 비율 0.6으로 잘못 통과했다. `refusal_acc` 0.75 → 0.5.
- **지연:** 29~42ms의 차이는 임베딩 호출의 편차로 보이며, 하이브리드가 더 빠르다는 뜻은 아니다. BM25 단독은 0.2ms 이하다. BM25 색인을 만드는 시간은 뺐다.

### 다음 가설 (아직 실행 안 함)

질문과 글을 함께 보고 관련성을 판단하는 cross-encoder 리랭커가 관련/무관 점수를 더 잘 분리할 것이다.

### 한계

- 표본이 20개다. 한 문제가 `refusal_acc`를 0.25, `hit@3`를 0.0625 움직인다.
- 골든셋 초안은 AI 코더가 쓰고 개발자가 검토했다. 실제 사용자의 질문이 아니다.
- `BM25_MATCH_MIN = 0.5`는 기본값 그대로다. 이 골든셋을 보고 고치면 같은 데이터로 튜닝하고 평가하는 것이 된다. 코사인 기준 0.5도 v1에서 소수의 질의로 정한 값이다.
- 글 1에는 시드 이후에 달린 댓글 1개가 청크에 들어 있어, 새로 seed한 DB와 점수가 조금 다를 수 있다.

## 2. 공식 MCP SDK 서버

### 목적

`tools.py`(같은 프로세스에서 함수 호출)와 MCP 서버(프로세스 사이의 프로토콜)의 차이를 확인한다.

### SDK 버전

`mcp` 2.3.0 (Python 3.15.0), MCP Inspector 2.13.0

### 구성

- `mcp_server/server.py`: 저수준 `Server`, stdio 전송. 도구 함수는 `tools.call_tool()`만 호출한다.
- 저수준 `Server`를 고른 이유: `tools.list_tools()`의 스키마를 그대로 넘기고 입력 검사를 `call_tool()`에 맡기기 위해서다. 공식 문서에 따르면 `MCPServer`는 SDK가 먼저 인자를 검사해서, 잘못된 값이 `call_tool()`까지 가지 않는다(직접 실험하지는 않았다).
- 대가: `mcp dev`는 `MCPServer`만 지원해서 Inspector를 직접 실행했다.

```bash
npx -y @modelcontextprotocol/inspector .venv/bin/python mcp_server/server.py
```

### 결과

`python mcp_server/test_client.py` (서버를 다른 작업 디렉터리에서 띄움)

| 항목 | 결과 |
|---|---|
| `list_tools`: 도구 3개 | PASS |
| `search_posts {"query": "프로세스 스레드"}` | PASS |
| `get_post {"post_id": 99999}` → `NOT_FOUND` | PASS |
| `search_posts {"limit": "abc"}` → `INVALID_ARGUMENT` | PASS |

Inspector의 Tools 탭에 도구 3개가 보였고, `get_post`, `search_posts`, `suggest_tags`를 호출해 결과를 받았다.

### 달라진 점 / 그대로인 점

| | `tools.py` 직접 호출 | MCP 서버 |
|---|---|---|
| 호출 | 같은 프로세스의 함수 호출 | 별도 프로세스와 stdin/stdout으로 메시지 교환 |
| 결과 | `{"ok", "tool", "result" 또는 "error"}` dict | 텍스트(JSON)와 `is_error` 표시 |
| 검색·검증·로그 | `call_tool()` | 그대로 `call_tool()` (`tools.py` 수정 없음) |
| 새로 신경 쓸 것 | | stdout에 `print` 금지, 경로와 `.env`를 프로젝트 기준으로 잡기, 오래 걸리는 호출은 스레드로 분리, 시작할 때 `tool_logs` 테이블 확인 |

`search_posts`에는 점수 기준이 없어서 0.5 아래의 글도 함께 돌려준다. 관련성 판단은 MCP 클라이언트의 몫이다.
