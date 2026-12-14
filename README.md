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
