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

// Agent 결과의 공통 부분(도구 경로, 통계, 실행 과정, 오류)을 container에 그린다
function renderTrace(container, data) {
  const stats = data.stats;
  container.replaceChildren(
    makeElement("p", `사용한 도구: ${data.tools_used.join(" → ") || "없음"}`, "meta"),
    makeElement("p", `tool ${stats.tool_calls}회 · LLM ${stats.llm_calls}회 · ${(stats.duration_ms / 1000).toFixed(1)}초`, "meta"),
  );

  if (data.errors.length > 0) {
    const box = makeElement("div", "", "warning");
    for (const message of data.errors) box.append(makeElement("div", message));
    container.append(box);
  }

  // <details>는 누르면 펼쳐지는 태그
  const details = document.createElement("details");
  details.append(makeElement("summary", "실행 과정 보기"));
  const list = document.createElement("ul");
  for (const step of data.steps) {
    const item = document.createElement("li");
    const head = [`${step.step}단계`, step.action, step.tool, `${step.duration_ms}ms`, step.ok ? "" : "실패"];
    item.append(
      makeElement("div", head.filter(Boolean).join(" · "), "meta"),
      makeElement("div", step.summary, "body"),
    );
    if (step.error) item.append(makeElement("div", step.error, "error"));
    list.append(item);
  }
  details.append(list);
  container.append(details);
}

// 글 상세로 가는 링크
function postLink(postId, text) {
  const link = makeElement("a", text);
  link.href = `post.html?id=${postId}`;
  return link;
}

const DUPLICATE_LABELS = { high: "높음", medium: "보통", low: "낮음", not_applicable: "해당 없음" };

// 관련 게시글 목록 <ul> (글쓰기 점검과 AI 도우미에서 함께 쓴다)
function relatedList(posts) {
  const list = document.createElement("ul");
  for (const post of posts) {
    const comments = post.comment_count === null ? "" : ` · 댓글 ${post.comment_count}개`;
    const item = document.createElement("li");
    item.append(
      postLink(post.post_id, post.title),
      makeElement("span", ` 점수 ${post.score.toFixed(3)}${comments}`, "meta"),
    );
    list.append(item);
  }
  if (posts.length === 0) list.append(makeElement("li", "없음"));
  return list;
}

// "2026-12-11T14:22:00" -> "14시간 전" (목록에서 사용)
function timeAgo(text) {
  const seconds = Math.floor((Date.now() - new Date(text)) / 1000);
  if (Number.isNaN(seconds)) return formatDate(text);
  if (seconds < 60) return "방금 전";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}분 전`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}시간 전`;
  if (seconds < 86400 * 7) return `${Math.floor(seconds / 86400)}일 전`;
  return formatDate(text).slice(0, 10);
}

// 나침반 아이콘 SVG. colors에 색을 1개 주면 단색 테두리, 3개 주면 테두리를 3등분해 칠한다
// (사용자 입력이 아닌 고정 값만 넣으므로 innerHTML을 써도 안전하다)
function compassIcon(colors, size) {
  const r = 18;
  const circumference = 2 * Math.PI * r;
  let ring;
  if (colors.length === 1) {
    ring = `<circle cx="22" cy="22" r="${r}" fill="none" stroke="${colors[0]}" stroke-width="4"/>`;
  } else {
    const gap = 3; // 구간 사이 틈
    const arc = circumference / colors.length - gap;
    ring = colors.map((color, i) =>
      `<circle cx="22" cy="22" r="${r}" fill="none" stroke="${color}" stroke-width="4"
        stroke-linecap="round" stroke-dasharray="${arc} ${circumference - arc}"
        transform="rotate(${-90 + (360 / colors.length) * i + 3} 22 22)"/>`).join("");
  }
  const north = colors.length === 1 ? colors[0] : "#2f2f2f";
  const wrapper = document.createElement("span");
  wrapper.className = "compass";
  wrapper.innerHTML =
    `<svg width="${size}" height="${size}" viewBox="0 0 44 44" aria-hidden="true">${ring}
      <path d="M22 9 L26 22 L18 22 Z" fill="${north}"/>
      <path d="M22 35 L26 22 L18 22 Z" fill="${north}" opacity="0.35"/>
      <circle cx="22" cy="22" r="2.5" fill="#fff"/></svg>`;
  return wrapper;
}

// ===== 공통 사이드바 =====
// 랩별 색과 한 줄 소개 (DB의 LABS 값과 이름이 같아야 한다)
const LAB_INFO = {
  "SW-AI랩":    { color: "#5ccf86", name: "SW-AI", desc: "AI-Native 개발자" },
  "게임랩":     { color: "#4fd3c0", name: "game", desc: "게임 제작자" },
  "게임테크랩": { color: "#5bb8e0", name: "game tech", desc: "게임 프로그래머" },
};

// 모든 화면 왼쪽에 같은 사이드바를 붙인다. current: "home" | "write" | "ask"
function renderSidebar(current) {
  const aside = makeElement("aside", "", "sidebar");

  const brand = document.createElement("a");
  brand.className = "brand";
  brand.href = "index.html";
  const mark = makeElement("div", "", "brand-mark");
  mark.append(compassIcon(Object.values(LAB_INFO).map((info) => info.color), 40));
  const names = document.createElement("div");
  names.append(makeElement("div", "정글 익명 게시판", "brand-title"), makeElement("div", "3개 랩 커뮤니티", "brand-sub"));
  brand.append(mark, names);

  const nav = makeElement("nav", "", "side-nav");
  for (const [key, label, href] of [["home", "홈", "index.html"], ["write", "글쓰기", "write.html"], ["ask", "AI 도우미", "ask.html"]]) {
    const link = makeElement("a", label, "side-link" + (key === current ? " current" : ""));
    link.href = href;
    nav.append(link);
  }

  const labs = makeElement("nav", "", "side-nav");
  labs.id = "side-labs";
  for (const [lab, info] of Object.entries(LAB_INFO)) {
    const link = makeElement("a", "", "side-link side-lab");
    link.href = `index.html?lab=${encodeURIComponent(lab)}`;
    link.dataset.lab = lab;
    link.append(compassIcon([info.color], 18), makeElement("span", lab));
    labs.append(link);
  }

  aside.append(brand, nav, makeElement("div", "랩별 보기", "side-section"), labs);
  document.body.classList.add("board-layout");
  document.body.prepend(aside);
  return aside;
}
