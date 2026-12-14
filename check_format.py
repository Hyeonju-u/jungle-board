from llm import embed
from rag import cosine

q = embed(["문맥 교환 비용"])[0]
titles = [
    "문맥 교환 비용이 뭔가요",
    "스레드 전환이 프로세스 전환보다 빠른 이유",
    "컨텍스트 스위칭은 왜 느린가요",
    "전공책 CSAPP 팝니다",
    "기계식 키보드 저렴하게 넘겨요",
]
for t, v in zip(titles, embed(titles)):
    print(round(cosine(q, v), 3), t)