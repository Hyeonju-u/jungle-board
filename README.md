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
