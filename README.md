# 정글 익명 게시판

`board` 폴더에서 실행합니다.

## 1. 가상환경 만들고 켜기

```bash
python3 -m venv .venv
```

```bash
source .venv/bin/activate
```

Windows는 `.venv\Scripts\activate`를 실행합니다.

## 2. 설치

```bash
pip install -r requirements.txt
```

## 3. seed 데이터 넣기

```bash
python seed.py
```

기존 `board.db`는 삭제되고 새로 만들어집니다.

## 4. 서버 실행

```bash
python app.py
```

브라우저에서 http://127.0.0.1:5001 을 엽니다. (macOS의 AirPlay가 5000번 포트를 쓰는 경우가 많아 5001번을 사용합니다.)

종료는 `Ctrl+C`입니다.

## 5. RAG 색인 실행

Ollama가 실행 중이어야 하고, `bge-m3` 모델이 있어야 합니다.

```bash
python rag_index.py
```

`chunks` 테이블을 비우고 보이는 글 전체를 다시 색인합니다. `python seed.py`로 DB를 새로 만든 뒤에는 꼭 다시 실행하세요. 새 글과 댓글은 저장할 때 자동으로 색인됩니다.

## 6. MCP tool 목록

AI가 호출하는 tool입니다. 정의는 `tools.py`에 있고 전부 읽기 전용입니다.

| 이름 | 설명 | 입력 (`*`는 필수) | 출력 |
|---|---|---|---|
| `search_posts` | 게시글 검색. `query`가 있으면 의미 검색, 없으면 최신순 | `query`(2~200자), `category`, `lab`, `days`(1~365), `limit`(1~10, 기본 5) | `count`, `posts[]`: `post_id`, `title`, `category`, `lab`, `created_at`, `score`, `snippet`(본문 앞 80자) |
| `get_post` | 글 1개의 본문과 댓글 | `post_id`*(1 이상의 정수) | `post_id`, `title`, `category`, `lab`, `tags`, `created_at`, `body`(1500자), `comments[]`(10개, 각 300자), 잘렸으면 `truncated` |
| `suggest_tags` | 태그 3개 추천 (저장하지 않음) | `title`*(1~100자), `body`*(1~5000자) | `tags[]` |

- `category`: 자유, Q&A, 번개, 중고거래 / `lab`: 게임랩, 게임테크랩, SW-AI랩
- 오류 코드: `UNKNOWN_TOOL`, `INVALID_ARGUMENT`, `NOT_FOUND`, `LLM_UNAVAILABLE`, `LLM_BAD_OUTPUT`, `INTERNAL`
- 테스트: `call_tool()`을 구현한 뒤 `python test_tools.py`

### 설계 원칙 (앞에 있을수록 우선)

1. **도구 명세와 설명**: 동사로 시작하는 이름, JSON Schema로 타입·필수·범위·허용값을 적고, 설명에 언제 쓰고 언제 쓰지 않는지를 밝힙니다.
2. **보안, 최소 권한**: 모든 tool은 읽기 전용입니다. tool 함수 안에서는 `SELECT`만 쓰고, `suggest_tags`도 추천만 합니다.
3. **LLM 친화적 오류 메시지**: 무엇이 틀렸고 어떻게 고치는지 한국어로 알려 줘서 AI가 다시 시도할 수 있게 합니다.
4. **컨텍스트 토큰 최소화**: tool은 3개만 노출하고, 핵심 필드만 돌려주며, 긴 글은 자르고 개수에 상한을 둡니다.
5. **전송 방식과 상태 관리**: 로컬 한 사용자용이라 같은 프로세스에서 `call_tool()`을 직접 호출합니다. tool은 상태를 갖지 않고, 기록은 `tool_logs`에만 남깁니다.

## 7. Agent 처리 흐름

`agent.py`의 `run_agent()`가 요청을 분류하고 유형에 맞게 실행합니다. 화면에서는 글쓰기의 "AI로 점검"과 AI 도우미의 "Agent에게 묻기"가 `POST /api/agent/run`을 호출합니다. Agent는 제안만 하고 글은 저장하지 않습니다.

| 유형 | 분류 키워드 (위에서부터 검사) | tool 순서 | 순서를 정하는 쪽 |
|---|---|---|---|
| `DUPLICATE_CHECK` | 올려도, 중복, 비슷한 글, 이미 있 ("AI로 점검"은 분류 없이 여기로) | `search_posts` → `get_post`(최대 2번) → `suggest_tags` → LLM 1회 | 코드 |
| `THREAD_SUMMARY` | `post_id`가 있고 댓글, 요약, 정리, 흐름 | `get_post` → LLM 1회 (댓글이 없으면 생략) | 코드 |
| `WRITING_HELP` | 제목·태그 + 추천, 지어, 만들어 | `suggest_tags` → LLM 1회 | 코드 |
| `QUESTION` | 그 외 | LLM이 고름 (`run_question_loop()`) | LLM |

테스트: `python test_agent.py`

### 카테고리별 중복 판정 규칙

| 카테고리 | `duplicate` | `suggestion` |
|---|---|---|
| Q&A, 선택 안 함 | 점수로 `high` / `medium` / `low` | 조건이 맞으면 `comment`, 아니면 `new_post` |
| 자유 | 점수로 `high` / `medium` / `low` | 항상 `new_post` |
| 번개, 중고거래 | `not_applicable` (관련 글은 참고로만 표시) | 항상 `new_post` |

### 한계점

- 같은 카테고리의 비슷한 형식 글(예: 번개 모집)은 임베딩 점수만으로 중복을 구분하기 어렵다(0.666 vs 0.665). 카테고리 규칙으로 보완했다.

### 설계 원칙 (앞에 있을수록 우선)

| 원칙 | 어떻게 지켰는지 |
|---|---|
| 1. 자율성 범위와 제어 루프 | 유형 3개는 코드가 순서를 정하고 `QUESTION`만 LLM이 고릅니다. tool 호출은 `MAX_STEPS`(5회)를 넘으면 실행되지 않습니다. 반복문의 중단 조건은 final 답변, 반복 한도, 해석 실패 2회 연속입니다. |
| 2. 원자적인 도구 | 새 tool 없이 `search_posts`, `get_post`, `suggest_tags`를 조합합니다. 모두 `call_tool()`로 호출하고, 실패 메시지는 다음 프롬프트와 결과의 `errors`에 남깁니다. |
| 3. 컨텍스트와 메모리 관리 | 질문을 프롬프트 맨 위에 매번 넣습니다. tool 결과는 600자 이내 요약만 쓰고, 최근 3단계만 자세히, 이전 단계는 한 줄로 넣습니다. 원문은 `agent_runs.steps`에만 저장합니다. |
| 4. 사람의 승인 | DB를 바꾸는 tool이 없습니다. 제목·태그는 "적용" 버튼으로 입력칸에만 채우고, 저장은 사용자가 누릅니다. |
| 5. 실행 추적과 평가 | 단계마다 종류, 도구, 시간, 성공 여부, 오류를 기록합니다. 실행마다 총 시간, tool·LLM 호출 수, 멈춘 이유를 `agent_runs`에 남깁니다. |

## 8. 통합 시나리오 실행 결과

(실행해 보고 채울 자리)
