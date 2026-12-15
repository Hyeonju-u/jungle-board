// 홈 화면 오른쪽 아래에 떠 있는 AI 챗봇.
// 질문은 /api/rag/ask(게시판 글 근거 답변)로 보낸다. app.js의 함수들을 함께 쓴다.
(function () {
  const QUICK_QUESTIONS = [
    "이번 주 번개 모임 있어?",
    "중고거래 글 뭐 올라왔어?",
    "PintOS 질문 있었어?",
    "게시판 이용 안내",
  ];
  const GUIDE_TEXT =
    "정글 익명 게시판은 SW-AI랩 · 게임랩 · 게임테크랩이 함께 쓰는 익명 커뮤니티예요.\n" +
    "• 글을 쓸 때 소속 랩을 꼭 골라 주세요.\n" +
    "• 카테고리는 자유 · Q&A · 번개 · 중고거래가 있어요.\n" +
    "• 저는 게시판에 올라온 글을 찾아보고 답해요. 궁금한 걸 편하게 물어보세요.";

  // ---------- 화면 만들기 ----------
  const launcher = makeElement("button", "", "chat-launcher");
  launcher.setAttribute("aria-label", "AI 챗봇 열기");
  const openIcon = makeElement("span", "", "chat-launcher-open");
  openIcon.innerHTML = // 고정 SVG (사용자 입력 아님)
    '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 18v-11a3 3 0 0 1 3-3h10a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3h-9z"/><circle cx="9" cy="10" r=".6" fill="#fff"/><circle cx="12" cy="10" r=".6" fill="#fff"/><circle cx="15" cy="10" r=".6" fill="#fff"/></svg>';
  const closeIcon = makeElement("span", "✕", "chat-launcher-close");
  launcher.append(openIcon, closeIcon);

  const panel = makeElement("section", "", "chat-panel");
  panel.setAttribute("aria-label", "AI 챗봇");

  // 머리글: 나침반 + 이름 + 상태
  const head = makeElement("header", "", "chat-head");
  const headText = document.createElement("div");
  headText.append(makeElement("div", "정글 AI 도우미", "chat-title"), makeElement("div", "게시판 글을 찾아서 답해요", "chat-sub"));
  const minimize = makeElement("button", "‹", "chat-icon-button");
  minimize.setAttribute("aria-label", "챗봇 닫기");
  minimize.addEventListener("click", () => toggle(false));
  head.append(minimize, compassIcon(Object.values(LAB_INFO).map((info) => info.color), 32), headText);

  // 접히는 공지
  const notice = document.createElement("details");
  notice.className = "chat-notice";
  notice.append(
    makeElement("summary", "📢 AI 답변은 게시판 글을 바탕으로 만들어져요"),
    makeElement("p", "답변이 틀릴 수 있으니 참고 게시글 링크로 원문을 꼭 확인해 주세요. 개인정보는 입력하지 마세요."),
  );

  const log = makeElement("div", "", "chat-log");
  const quick = makeElement("div", "", "chat-quick");

  const form = makeElement("form", "", "chat-form");
  const input = document.createElement("input");
  input.type = "text";
  input.placeholder = "메시지를 입력하세요";
  input.setAttribute("aria-label", "메시지");
  input.maxLength = 300;
  const sendButton = makeElement("button", "↑", "chat-send");
  sendButton.setAttribute("aria-label", "보내기");
  form.append(input, sendButton);

  const body = makeElement("div", "", "chat-body");
  body.append(notice, log, quick);
  panel.append(head, body, form);
  document.body.append(panel, launcher);

  // ---------- 동작 ----------
  let busy = false;

  function toggle(open) {
    document.body.classList.toggle("chat-open", open);
    launcher.setAttribute("aria-label", open ? "AI 챗봇 닫기" : "AI 챗봇 열기");
    if (open) setTimeout(() => input.focus(), 150);
  }
  launcher.addEventListener("click", () => toggle(!document.body.classList.contains("chat-open")));

  function scrollDown() { body.scrollTop = body.scrollHeight; }

  function now() {
    return new Date().toLocaleTimeString("ko-KR", { hour: "numeric", minute: "2-digit" });
  }

  // 봇 말풍선. extra는 말풍선 아래에 붙일 요소(참고 글 목록 등)
  function botSay(text, extra, className) {
    const row = makeElement("div", "", "chat-row bot");
    const bubble = makeElement("div", text, "chat-bubble" + (className ? " " + className : ""));
    if (extra) bubble.append(extra);
    row.append(bubble, makeElement("div", `정글 AI 도우미 · ${now()}`, "chat-time"));
    log.append(row);
    scrollDown();
    return row;
  }

  function userSay(text) {
    const row = makeElement("div", "", "chat-row user");
    row.append(makeElement("div", text, "chat-bubble"));
    log.append(row);
    scrollDown();
  }

  function renderQuick() {
    quick.replaceChildren();
    for (const question of QUICK_QUESTIONS) {
      const chip = makeElement("button", question, "chat-chip");
      chip.type = "button";
      chip.addEventListener("click", () => ask(question));
      quick.append(chip);
    }
  }

  function sourceList(sources) {
    const box = makeElement("div", "", "chat-sources");
    box.append(makeElement("div", "참고 게시글", "chat-sources-title"));
    for (const source of sources.slice(0, 3)) {
      const link = makeElement("a", source.title);
      link.href = `post.html?id=${source.post_id}`;
      box.append(link);
    }
    return box;
  }

  async function ask(question) {
    question = question.trim();
    if (busy || question.length < 2) return;
    userSay(question);
    quick.replaceChildren(); // 대화 중에는 빠른 질문을 숨긴다

    if (question === "게시판 이용 안내") {
      botSay(GUIDE_TEXT);
      renderQuick();
      return;
    }

    busy = true;
    sendButton.disabled = true;
    const typing = botSay("", null, "typing");
    typing.querySelector(".chat-bubble").append(makeElement("span"), makeElement("span"), makeElement("span"));

    try {
      const data = await postJson("/api/rag/ask", { question: question });
      typing.remove();
      const extra = data.sources && data.sources.length > 0 ? sourceList(data.sources) : null;
      botSay(data.answer, extra, data.enough ? "" : "weak");
    } catch (error) {
      typing.remove();
      botSay(error.message || "답변을 가져오지 못했어요. 잠시 후 다시 시도해 주세요.", null, "error");
    } finally {
      busy = false;
      sendButton.disabled = false;
      renderQuick();
      input.focus();
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = input.value;
    input.value = "";
    ask(text);
  });

  // 첫 인사
  botSay("안녕하세요, 정글 AI 도우미예요 👋\n\n게시판에 올라온 글을 찾아서 답해 드려요.\n번개 모임, 중고거래, 공부하다 막힌 질문까지 편하게 물어보세요.");
  renderQuick();
})();
