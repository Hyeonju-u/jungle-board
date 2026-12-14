import numpy as np
from llm import embed


def cosine(a, b):
    a = np.array(a)
    b = np.array(b)
    # TODO: 내적 / (a의 길이 × b의 길이) 를 return
    return  np.dot(a,b) / (np.linalg.norm(a) * np.linalg.norm(b))

sentences = [
    "문맥 교환 비용이 뭔가요",                              # [0] 기준
    "컨텍스트 스위칭은 왜 느린가요",                         # 뜻 비슷 (짧음)
    "스레드 전환이 프로세스 전환보다 빠른 이유가 궁금합니다",   # 뜻 비슷
    "CPU가 작업을 바꿀 때 레지스터를 저장하고 복원하는 과정",   # 뜻 비슷 (설명형)
    "malloc에서 explicit free list는 어떻게 구현하나요",      # 같은 CS지만 다른 주제
    "기계식 키보드 팝니다",                                  # 완전 다름
    "오늘 저녁 치킨 번개 하실 분",                            # 완전 다름
]
vecs = embed(sentences)

# TODO: 기준(0번)과 나머지 각각의 점수를 구해서, 점수가 높은 순으로 출력
def search(question, k=7):
        s = embed([question])[0]
        scores =[]
        for i in range(len(sentences)): 
                sc = cosine(s,vecs[i])
                scores.append((sc,sentences[i]))
        scores.sort(reverse=True)
        return scores[:k]
        
for score, text in search("문맥 교환 비용이 뭔가요", k=7):
    print(round(score, 3), text)

