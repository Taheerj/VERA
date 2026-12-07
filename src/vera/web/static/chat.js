const list = document.querySelector("#chat-list");
const thread = document.querySelector("#messages");
const form = document.querySelector("#composer");
const prompt = document.querySelector("#prompt");
const send = form.querySelector("button");
const title = document.querySelector("#chat-title");
const state = document.querySelector("#model-state");
const mood = document.querySelector("#mood");
const clock = document.querySelector("#clock");
let current = null;
let sending = false;

function escape(text) {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function stamp(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function tick() {
  clock.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

async function read(url, options) {
  const response = await fetch(url, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "The chat window could not reach her.");
  return payload;
}

function paintStatus(status) {
  const label = status.state === "ready" ? "ready" : status.state === "error" ? "unavailable" : status.state === "off" ? "standby" : "loading";
  state.textContent = label;
  mood.dataset.mood = status.state === "error" ? "error" : sending ? "thinking" : "listening";
  mood.textContent = sending ? "thinking" : "chat";
}

async function refreshStatus() {
  try {
    paintStatus(await read("/api/status"));
  } catch (_error) {
    state.textContent = "reconnecting";
    mood.dataset.mood = "reconnecting";
  }
}

function paintList(chats) {
  list.replaceChildren();
  if (!chats.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "No conversations yet.";
    list.append(empty);
    return;
  }
  for (const chat of chats) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "chat-item" + (chat.id === current ? " on" : "");
    button.innerHTML = `${escape(chat.title)}<small>${escape(stamp(chat.updated_at))}</small>`;
    button.addEventListener("click", () => openChat(chat.id));
    list.append(button);
  }
}

function inline(text) {
  const codes = [];
  const masked = text.replace(/`([^`]+)`/g, (_, code) => {
    const token = `\u0001${codes.length}\u0001`;
    codes.push(`<code>${code}</code>`);
    return token;
  });
  const linked = masked
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  return linked.replace(/\u0001(\d+)\u0001/g, (_, index) => codes[Number(index)] || "");
}

function renderMarkdown(source) {
  const raw = String(source || "").replace(/\r\n/g, "\n");
  const fences = [];
  const masked = raw.replace(/```[^\n]*\n([\s\S]*?)```/g, (_, code) => {
    const token = `\u0000${fences.length}\u0000`;
    fences.push(`<pre><code>${escape(code.replace(/\n$/, ""))}</code></pre>`);
    return token;
  });
  const html = [];
  let list = "";
  let paragraph = [];

  function closeList() {
    if (!list) return;
    html.push(list === "ul" ? "</ul>" : "</ol>");
    list = "";
  }

  function flushParagraph() {
    if (!paragraph.length) return;
    html.push(`<p>${inline(paragraph.join(" "))}</p>`);
    paragraph = [];
  }

  for (const line of escape(masked).split("\n")) {
    const fence = /^\u0000(\d+)\u0000$/.exec(line.trim());
    if (fence) {
      flushParagraph();
      closeList();
      html.push(fences[Number(fence[1])] || "");
      continue;
    }
    const trimmed = line.trim();
    if (!trimmed) {
      flushParagraph();
      closeList();
      continue;
    }
    if (/^([-_=*])\1{2,}$/.test(trimmed)) {
      flushParagraph();
      closeList();
      if (trimmed.length === 3) html.push("<hr>");
      continue;
    }
    const heading = /^(#{1,3})\s+(.+)$/.exec(trimmed);
    if (heading) {
      flushParagraph();
      closeList();
      const level = heading[1].length;
      html.push(`<h${level}>${inline(heading[2])}</h${level}>`);
      continue;
    }
    const quote = /^&gt;\s?(.*)$/.exec(trimmed);
    if (quote) {
      flushParagraph();
      closeList();
      html.push(`<blockquote>${inline(quote[1])}</blockquote>`);
      continue;
    }
    const bullet = /^[-*]\s+(.+)$/.exec(trimmed);
    if (bullet) {
      flushParagraph();
      if (list !== "ul") {
        closeList();
        html.push("<ul>");
        list = "ul";
      }
      html.push(`<li>${inline(bullet[1])}</li>`);
      continue;
    }
    const numbered = /^\d+\.\s+(.+)$/.exec(trimmed);
    if (numbered) {
      flushParagraph();
      if (list !== "ol") {
        closeList();
        html.push("<ol>");
        list = "ol";
      }
      html.push(`<li>${inline(numbered[1])}</li>`);
      continue;
    }
    closeList();
    paragraph.push(trimmed);
  }
  flushParagraph();
  closeList();
  return html.join("");
}

function paintMessages(chat) {
  title.textContent = chat.title || "New chat";
  thread.replaceChildren();
  if (!chat.messages.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "Write the first line.";
    thread.append(empty);
    return;
  }
  for (const message of chat.messages) {
    const role = message.role === "user" ? "user" : "vera";
    const block = document.createElement("article");
    block.className = `bubble ${role}`;
    const label = document.createElement("span");
    label.textContent = role === "user" ? "You" : "Vera";
    const body = document.createElement("div");
    body.className = "body";
    if (role === "vera") body.innerHTML = renderMarkdown(message.content);
    else body.textContent = message.content;
    block.append(label, body);
    thread.append(block);
  }
  thread.scrollTop = thread.scrollHeight;
}

async function loadList() {
  const payload = await read("/api/chats");
  paintList(payload.chats);
  return payload.chats;
}

async function openChat(id) {
  current = id;
  const chat = await read(`/api/chats/${id}`);
  paintMessages(chat);
  const chats = await loadList();
  if (!chats.some((item) => item.id === id)) paintList(chats);
  prompt.focus();
}

async function startChat() {
  const chat = await read("/api/chats", { method: "POST" });
  await openChat(chat.id);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = prompt.value.trim();
  if (!text || sending || current == null) return;
  sending = true;
  prompt.value = "";
  prompt.disabled = true;
  send.disabled = true;
  mood.dataset.mood = "thinking";
  mood.textContent = "thinking";
  try {
    const chat = await read(`/api/chats/${current}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text })
    });
    paintMessages(chat);
    await loadList();
  } catch (error) {
    const block = document.createElement("p");
    block.className = "empty";
    block.textContent = error.message;
    thread.append(block);
  } finally {
    sending = false;
    prompt.disabled = false;
    send.disabled = false;
    prompt.focus();
    refreshStatus();
  }
});

document.querySelector("#new-chat").addEventListener("click", () => {
  if (!sending) startChat();
});

tick();
setInterval(tick, 1000);
refreshStatus();
setInterval(refreshStatus, 2000);

loadList()
  .then((chats) => (chats.length ? openChat(chats[0].id) : startChat()))
  .catch((error) => {
    thread.innerHTML = `<p class="empty">${escape(error.message)}</p>`;
  });
