# 정글 익명 커뮤니티 AI 도우미

크래프톤 정글 **게임랩 · 게임테크랩 · SW-AI랩**이 함께 쓰는 익명 게시판에 RAG, MCP tool, Agent를 붙인 AI 도우미입니다.

---

## 1. 문제 정의

세 랩이 한 게시판에서 질문하고 답하는 공간에는 세 가지가 필요하다고 봤습니다.

| 필요한 것 | 해결 기술 | 이 프로젝트에서 |
|---|---|---|
| 이미 있는 답을 찾는다 | **RAG** | 질문과 의미가 가까운 게시글을 검색해 그 글만 근거로 답변 (grounded answer) |
| AI가 게시판 데이터를 안전하게 조회한다 | **MCP tool** | 게시판 기능을 tool로 정의 (name, description, JSON Schema), 읽기 전용 |
| 글을 올리기 전에 중복을 점검하고 제안한다 | **Agent** | "AI로 점검": 유사 글 검색 → 상세 조회 → 중복 판단 → 제목·태그 제안 |

작성자는 항상 "익명"이고, 글과 댓글에는 소속 랩을 반드시 표시합니다. 카테고리는 `자유`, `Q&A`, `번개`(즉석 소모임), `중고거래`입니다.

---
## 2. 구조

![구조도](docs/architecture.png)

```
브라우저 (목록 / 상세 / 글쓰기 / AI 도우미)
   │ fetch
Flask (app.py)
   ├─ /api/posts ...           게시판 CRUD
   ├─ /api/rag/ask        ──→  rag.py     질문 임베딩 → 코사인 유사도 → top-k → grounded answer
   └─ /api/agent/run      ──→  agent.py   요청 분류 → 유형별 처리 → 실행 기록
                                  │ call_tool(name, args)
                               tools.py   tool 정의 · 입력 검증 · 실행 · 호출 로그
                                  │
                               llm.py     generate() / embed()
                                  │
                               Ollama (로컬)  qwen3:8b (생성), bge-m3 (임베딩, 1024차원)
SQLite: posts, comments, chunks, tool_logs, agent_runs

외부 MCP 클라이언트 (MCP Inspector 등)
   │ stdio
mcp_server/server.py  공식 MCP SDK 서버  ──→  tools.py의 call_tool()
```

### 왜 로컬 모델인가
- **데이터 외부 전송 없음**: 익명 게시글과 질문을 외부 AI 서버로 보내지 않고 로컬에서 생성과 임베딩을 모두 처리합니다.
- **비용**: API 크레딧 없이 반복 실험할 수 있습니다.
- **교체 가능**: LLM 호출을 `llm.py`의 `generate()`, `embed()`에 모아서, `.env`와 이 파일만 바꾸면 상용 API로 교체할 수 있습니다.

---

## 3. 세 기술의 구현 우선순위

### RAG: 검색 품질 우선
| 우선순위 | 적용 |
|---|---|
| 데이터 정제와 청킹 | 제목·분류·랩·태그·본문·댓글을 문서 하나로 합침. 숨김 글·댓글 제외. 청크 크기 500자 / 오버랩 100자 (게시글은 대부분 청크 1개) |
| 검색 전략 | 다국어 임베딩 `bge-m3`, 코사인 유사도, top-k = 3 |
| 유사도 임계값 | top-1 점수 < **0.5**(similarity threshold)면 LLM을 호출하지 않고 근거 부족 응답 (임계값은 4장 실험으로 결정) |
| 프롬프트 제약 | 참고 게시글 내용만 근거로 답변. 출처는 코드가 계산한 `sources`로 표시 |
| 하지 않은 것 | 하이브리드 검색, 리랭커: 게시글 30개 규모에서 효과 대비 지연이 커서 제외 |

### MCP tool: tool 정의 우선
| 우선순위 | 적용 |
|---|---|
| tool 정의 | tool 3개를 name·description·input schema(JSON Schema)로 정의. description에 "언제 쓰고 언제 쓰지 말지", 다음에 호출할 tool을 명시 |
| 최소 권한 (least privilege) | 3개 모두 **읽기 전용**. 글 저장·수정·삭제 도구는 만들지 않음 |
| LLM 친화적 오류 응답 | 오류 코드 6종 + 수정 방법이 담긴 메시지 (LLM이 읽고 재시도 가능) (예: `category는 자유, Q&A, 번개, 중고거래 중 하나여야 합니다. 받은 값: '게임평가'`) |
| 컨텍스트 토큰 최소화 | 목록 검색은 본문 대신 앞 80자. 상세 조회는 본문 1500자, 댓글 10개 상한 |
| 호출 로그 | 모든 tool call을 `tool_logs`에 저장 (입력, 성공 여부, 오류, 소요 시간) |
| 표준 프로토콜 노출 | 같은 tool 3개를 공식 MCP SDK 서버(`mcp_server/server.py`, stdio)로도 노출. 서버는 `call_tool()`만 호출하고, 실패는 `is_error`와 오류 코드·메시지로 전달. Agent는 지금처럼 함수를 직접 호출 |

### Agent: 자율성 범위 우선
| 우선순위 | 적용 |
|---|---|
| 자율성 범위와 제어 루프 | 실패하면 안 되는 흐름(중복 점검, 글쓰기 보조, 댓글 요약)은 **코드가 tool 호출 순서를 정하는 워크플로우**. 자유 질문만 **LLM이 tool을 선택하는 Agent 루프** |
| 가드레일 | tool call 최대 5회(`MAX_STEPS`), 최대 반복 횟수 7회(`MAX_ROUNDS`), 중복 tool call 차단, 출력 파싱 실패 2회 연속 시 중단, tool call 0회 상태의 final 거부 |
| 컨텍스트 관리 | 목표(사용자 질문)를 매 반복 프롬프트 맨 위에 배치. 히스토리는 최근 3단계만 상세, 이전 단계는 한 줄 요약. tool 결과는 600자로 요약 |
| Human-in-the-loop | Agent는 제안만 함. 제목·태그 [적용] 버튼은 입력칸만 채우고, **저장은 사용자가 직접** |
| 트레이싱 | 단계별 종류·도구·요약·소요 시간·오류, 실행별 도구 호출 수·LLM 호출 수·총 시간·멈춘 이유를 `agent_runs`에 저장 |

---

## 4. 핵심 실험: 8B 모델에게 판단을 맡길 수 있는가

구현하면서 같은 질문을 세 번 확인했습니다.

| # | 가설 | 결과 | 조치 |
|---|---|---|---|
| 1 | 프롬프트에 "출처를 [글 12]처럼 적어"라고 하면 출처를 정확히 적는다 | 근거가 글 1인데 **존재하지 않는 [글 12]**를 적음 (출처 환각, 프롬프트 예시 숫자를 그대로 사용) | 출처는 **코드가 계산한 `sources`**로 표시 |
| 2 | "관련 글이 없으면 거절하라"를 LLM에게 맡겨도 된다 | 국밥 번개 글(0.602)을 찾았는데 **"찾을 수 없습니다"**라고 거절 (과잉 거절) | 거절 판단은 **코드(유사도 임계값)**만 하고 프롬프트에서 제거 → 글 20을 소개 |
| 3 | "검색 결과가 0건이면 조건을 줄여 다시 검색하라"를 따른다 | 질문에 없는 `lab`, `days` 조건을 붙여 0건 → 규칙을 문장으로 **따라 말하기만** 하고 재검색하지 않음. 1회 거부해도 같음 | **코드가 조건을 줄여 재검색**하고, 찾은 글만으로 답변 생성 → 글 9(기계식 키보드) 발견 |

**결론: 판단은 코드, 생성은 LLM.** 점수 비교, 거절, 재검색, 중복 판정 같은 판단은 코드가 하고, LLM은 답변·요약·제목 문장을 생성합니다.

### 유사도 임계값 0.5를 정한 실험
| 질문 | 1등 | 2등 | 3등 | 4등 |
|---|---|---|---|---|
| "문맥 교환 비용" (짧은 키워드) | 0.631 문맥 교환 ✅ | 0.459 CSAPP 전공책 ❌ | 0.458 기계식 키보드 ❌ | 0.422 스레드 전환 ✅ |
| "프로세스나 스레드를 바꿀 때 생기는 문맥 교환 비용이 왜 큰지 궁금해요" | 0.680 문맥 교환 ✅ | 0.636 스레드 전환 ✅ | 0.615 컨텍스트 스위칭 ✅ | 0.433 CSAPP 전공책 ❌ |

- 제목만 비교해도 키보드 글이 2등(0.486) → 문서 형식이 아니라 **"비용"(시간 비용 / 가격)의 중의성**이 원인
- 자연스러운 문장에서 관련 글(0.615 이상)과 무관한 글(0.433 이하) 사이에 간격이 생겨 임계값을 **0.45 → 0.5**로 결정

### 속도
| 단계 | 개선 전 | 개선 후 |
|---|---|---|
| 검색 | 0.07초 | - |
| 답변 생성 | 19.70초 | **8.36초** |

생성 시간이 출력 토큰 수에 비례해서, 답변을 3~4문장으로 제한하고 모델을 메모리에 유지(`keep_alive`)했습니다.

---

## 5. 통합 시나리오 실행 결과

글쓰기 화면 → 초안 입력 → **"AI로 점검"**

**입력** (카테고리 Q&A)
> 제목: 프로세스랑 스레드 전환 비용
> 본문: 프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다. 이 질문을 올려도 될까요?

**결과**
| 항목 | 결과 |
|---|---|
| 중복 가능성 | **높음** |
| 관련 게시글 | 글 17 스레드 전환이 프로세스 전환보다 빠른 이유 (0.707, 댓글 2) / 글 1 문맥 교환 비용이 뭔가요 (0.663, 댓글 4) / 글 8 컨텍스트 스위칭은 왜 느린가요 (0.627) |
| 제안 | **글 17에 댓글로 질문** |
| 개선된 제목 | 문맥 교환 비용과 스레드 전환 효율성 |
| 추천 태그 | 프로세스, 스레드, 문맥교환 |
| 사용한 도구 | `search_posts → get_post → get_post → suggest_tags` |
| 통계 | 도구 4회 · LLM 1회 · 약 7~10초 |

사용자는 제안을 보고 [제목에 적용] / [태그에 적용]을 누른 뒤, 직접 저장합니다.

**카테고리 규칙**: 같은 형식의 모집 글은 유사도만으로 중복을 가를 수 없었습니다 (볼링 번개 ↔ 보드게임 번개 0.666, 실제 중복 글 0.665). 그래서 **Q&A만 중복 판정**하고, 번개·중고거래는 매번 새 글이 맞으므로 `해당 없음`으로 처리합니다.

---

## 6. 테스트 질문과 결과

### RAG (`/api/rag/ask`)
| # | 질문 | 결과 |
|---|---|---|
| 1 | 프로세스나 스레드를 바꿀 때 생기는 문맥 교환 비용이 왜 큰지 궁금해요 | 글 1·17·8 근거로 직접 비용(레지스터)과 간접 비용(캐시·TLB) 설명 |
| 2 | 레디스 클러스터 설정하는 방법 알려줘 | 근거 부족 (1등 0.422 < 0.5, LLM 호출 안 함) |
| 3 | 문맥 교환 비용 | 임계값을 넘은 글 1만 근거로 사용, 키보드·전공책 글 제외 |
| 4 | malloc 구현할 때 free list 방식은 어떤 게 나아요? | 글 4·13 근거로 implicit/explicit/segregated 비교 |
| 5 | 요즘 같이 밥 먹을 번개 있어요? | 글 20 "점심에 국밥 드실 분" 소개 (12시 20분, 1층 로비) |

### MCP tool (`test_tools.py`): 11/11
| 입력 | 기대 결과 |
|---|---|
| `search_posts {"query": ...}` / `{"category": "번개", "limit": 3}` | 정상 |
| `get_post {"post_id": 1}` / `suggest_tags {...}` | 정상 |
| `delete_post` | `UNKNOWN_TOOL` |
| `get_post {}` / `{"category": "게임평가"}` / `{"limit": 50}` / `{"keyword": ...}` / `{"post_id": "1"}` | `INVALID_ARGUMENT` + 고치는 방법 |
| `get_post {"post_id": 9999}` | `NOT_FOUND` |
| 위 호출 전체 | `tool_logs`에 기록 |

### MCP 서버 (`mcp_server/test_client.py`): 4/4
공식 SDK 클라이언트가 서버를 별도 프로세스로 띄워 stdio로 호출합니다.

| 호출 | 결과 |
|---|---|
| `list_tools` | 도구 3개 |
| `search_posts {"query": "프로세스 스레드"}` | 정상 |
| `get_post {"post_id": 99999}` | `NOT_FOUND` 전달 |
| `search_posts {"limit": "abc"}` | `INVALID_ARGUMENT` 전달 |

### Agent (`test_agent.py`): 7/7
| # | 요청 | 유형 | 결과 |
|---|---|---|---|
| 1 | 문맥 교환 초안 점검 (Q&A) | 중복 확인 | 높음, 글 17에 댓글 제안 |
| 2 | 볼링 번개 초안 점검 (번개) | 중복 확인 | 해당 없음, 새 글 |
| 2-1 | 같은 초안을 Q&A로 점검 | 중복 확인 | 높음 (한계 사례로 기록) |
| 3 | 제목이랑 태그 추천해줘: 유니티 점프 판정이 씹혀요 | 글쓰기 보조 | 제목 후보 2개, 태그 3개 |
| 4 | 글 1 댓글 흐름 정리해줘 | 댓글 요약 | 랩별 의견 요약 |
| 5 | 글 9999 댓글 요약해줘 | 댓글 요약 | 실패, LLM 호출 없이 NOT_FOUND 이유 반환 |
| 6 | 요즘 키보드 파는 사람 있어? | 게시판 질문 | 0건 → 코드가 조건 완화 후 재검색 → 글 9 소개 (`search_posts` 2회) |

---

## 7. 배운 점
- RAG 답변 품질은 LLM보다 **검색 결과**에 먼저 좌우됩니다. 짧은 질문 하나로 무관한 글이 상위에 올라왔습니다.
- 유사도 점수는 절대값이 아니라 상대적 순위 지표이므로, 임계값은 **실제 데이터로 측정**해서 정해야 했습니다.
- LLM은 tool의 **description과 input schema만 보고** 선택하므로 tool 정의가 중요하고, 잘못된 입력은 검증으로 막고 수정 방법을 응답해야 합니다.
- 작은 모델은 규칙을 이해해도 행동으로 옮기지 않는 경우가 있어서, **판단은 코드, 생성은 LLM**으로 역할을 나눴습니다.

## 8. 한계와 개선 아이디어
| 한계 | 개선 아이디어 |
|---|---|
| 짧은 키워드 질문에 약함 (중의적 단어) | 하이브리드 검색(키워드 + 의미), 짧은 질문은 LLM으로 풀어 쓴 뒤 검색 |
| 같은 형식의 글은 유사도로 중복 구분 불가 | 카테고리 규칙으로 보완함. 장기적으로 LLM 비교 판정 + 사람 확인 |
| 8B 모델이 질문에 없는 검색 조건을 생성함 | 조건 검증을 코드로 추가, 더 큰 모델 또는 상용 API와 비교 |
| 태그 추천이 기존 태그 체계를 모름 | 자주 쓰는 태그 목록을 프롬프트에 제공 |
| "요즘" 같은 시간 표현 처리 없음 | 날짜 정보를 문서와 검색 조건에 반영 |
| 게시글을 통한 프롬프트 인젝션 미대응 | 외부 글은 데이터로만 취급하는 구분자·검증 추가 |
| MCP 서버는 로컬 stdio만 지원, Agent는 MCP를 거치지 않음 | HTTP 전송과 인증 추가, Agent를 MCP 클라이언트로 전환 |
| 로그인·권한 관리 없음 | 과제 범위 밖 |

---

## 부록 A. 실행 방법

```bash
# 1. 모델 준비 (Ollama 설치 후)
ollama pull qwen3:8b
ollama pull bge-m3

# 2. 가상환경과 패키지
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. 환경 변수: .env
OLLAMA_URL=http://localhost:11434
GEN_MODEL=qwen3:8b
EMBED_MODEL=bge-m3

# 4. DB 초기화 → RAG 색인 → 서버 실행
python seed.py
python rag_index.py
python app.py        # http://127.0.0.1:5001

# 5. 테스트
python test_tools.py
python test_agent.py
python mcp_server/test_client.py   # Ollama 실행과 RAG 색인이 필요

# 6. (선택) MCP Inspector로 직접 호출해 보기 (Node.js 필요, 가상환경이 켜진 상태)
npx -y @modelcontextprotocol/inspector python mcp_server/server.py
```

## 부록 B. 사용 기술
Python, Flask, SQLite, HTML/CSS/JavaScript(fetch), NumPy(코사인 유사도), MCP Python SDK(`mcp[cli]`), Ollama(`qwen3:8b`, `bge-m3`)

## 부록 C. 웹 화면
| 화면 | 기능 |
|---|---|
| 목록 (`index.html`) | 제목·랩·카테고리·태그·작성일·댓글 수, 페이지 나누기 |
| 상세 (`post.html`) | 본문, 댓글(오래된 순), 댓글 작성 |
| 글쓰기 (`write.html`) | 제목·본문·랩·카테고리·태그 입력, **AI로 점검** |
| AI 도우미 (`ask.html`) | RAG 질문, Agent 실행, 답변·참고 게시글·사용한 tool·실행 로그 |

## 부록 D. API
| Method | Path | 역할 |
|---|---|---|
| GET | `/api/posts?page=1&size=10` | 게시글 목록 (최신순, 페이지 나누기) |
| GET | `/api/posts/<id>` | 게시글 상세 + 댓글 |
| POST | `/api/posts` | 게시글 작성 (작성 후 RAG 재색인) |
| POST | `/api/posts/<id>/comments` | 댓글 작성 (작성 후 재색인) |
| POST | `/api/rag/ask` | 게시판 데이터 기반 질문 답변 |
| POST | `/api/agent/run` | 자연어 요청으로 Agent 실행 (`mode`: `auto` / `check`) |

## 부록 E. 데이터 구조
| 테이블 | 주요 칸 |
|---|---|
| `posts` | id, title, body, author, lab, category, tags(JSON), status(visible/review/blocked), created_at |
| `comments` | id, post_id, author, lab, body, status, created_at |
| `chunks` | id, post_id, chunk_index, chunk_text, embedding(1024차원 JSON) |
| `tool_logs` | tool_name, input_json, ok, error_code, error, duration_ms, created_at |
| `agent_runs` | request, request_type, tools_used, steps, final, ok, stopped_reason, tool_calls, llm_calls, duration_ms |

## 부록 F. MCP tool 목록
| 도구 | 입력 | 출력 | 설명 |
|---|---|---|---|
| `search_posts` | query?, category?, lab?, days?, limit(1~10) | 글 목록 (본문 대신 앞 80자, 점수) | query가 있으면 의미 검색, 없으면 조건으로 최신 글 |
| `get_post` | post_id (정수, 필수) | 본문 + 댓글 | 목록에서 찾은 글을 자세히 볼 때 |
| `suggest_tags` | title, body (필수) | 태그 3개 | 추천만 하고 저장하지 않음 |

## 부록 G. Agent 처리 흐름
| 유형 | 분류 키워드 | 도구 순서 |
|---|---|---|
| 중복 확인 ("AI로 점검") | 올려도, 중복, 비슷한 글 / `mode=check` | search_posts → get_post(최대 2) → suggest_tags → LLM(제목·이유) |
| 글쓰기 보조 | 제목·태그 + 추천 | suggest_tags → LLM(제목 후보 2개) |
| 댓글 요약 | post_id + 댓글·요약·정리 | get_post → LLM(요약) |
| 게시판 질문 | 그 외 | LLM이 tool 선택 (Agent 루프, 3장 가드레일 적용) |
