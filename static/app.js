// 모든 화면이 같이 쓰는 함수 모음

// fetch 공통 함수: 성공하면 JSON을 돌려주고, 실패하면 서버의 error 메시지로 예외를 던진다
async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error);
    error.status = response.status; // 404인지 400인지 호출한 쪽에서 구분할 수 있게
    throw error;
  }
  return data;
}

// JSON 본문을 담은 POST 요청
function postJson(path, body) {
  return api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// 서버의 LABS, CATEGORIES 값으로 <select>를 채운다
function fillSelect(select, values) {
  select.append(new Option("선택하세요", ""));
  for (const value of values) {
    select.append(new Option(value, value));
  }
}

// 태그 만들기. 사용자가 쓴 글은 innerHTML이 아니라 textContent로 넣어야 안전하다(XSS 방지)
function makeElement(tagName, text, className) {
  const element = document.createElement(tagName);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

// "2026-12-11T14:22:00" -> "2026-12-11 14:22"
function formatDate(text) {
  return text.replace("T", " ").slice(0, 16);
}

// 랩 · 카테고리 · 태그 · 작성일 한 줄 (목록과 상세에서 사용)
function metaText(post) {
  const tags = post.tags.map((tag) => "#" + tag).join(" ");
  return [post.author, post.lab, post.category, tags, formatDate(post.created_at)]
    .filter(Boolean) // 태그가 없으면 빈 칸을 뺀다
    .join(" · ");
}
