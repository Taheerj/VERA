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
    block.innerHTML = `<span>${role === "user" ? "You" : "Vera"}</span><p>${escape(message.content)}</p>`;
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
