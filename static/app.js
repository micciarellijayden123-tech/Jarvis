const form = document.querySelector("#chat-form");
const input = document.querySelector("#message");
const messages = document.querySelector("#messages");
const feedback = document.querySelector("#feedback");
const sendButton = document.querySelector("#send-button");
const micButton = document.querySelector("#mic-button");
const installButton = document.querySelector("#install-button");
const clock = document.querySelector("#clock");
let installPrompt = null;
let speechGeneration = 0;
let speechQueue = [];

function getJarvisVoice() {
  const voices = window.speechSynthesis.getVoices();
  const preferredNames = [
    "Microsoft Ryan",
    "Microsoft George",
    "Google UK English Male",
    "Daniel",
    "Arthur",
    "Microsoft David",
    "Microsoft Mark"
  ];

  for (const name of preferredNames) {
    const voice = voices.find((item) =>
      item.name.toLowerCase().includes(name.toLowerCase())
    );
    if (voice) return voice;
  }

  return voices.find((voice) =>
    voice.lang.toLowerCase().startsWith("en-gb")
  ) || null;
}

function prepareSpeechText(text) {
  return text
    .replace(/https?:\/\/\S+/g, "link")
    .replace(/`{1,3}([^`]+)`{1,3}/g, "$1")
    .replace(/[*_#]/g, " ")
    .replace(/&/g, " and ")
    .replace(/\+/g, " plus ")
    .replace(/@/g, " at ")
    .replace(/\s+/g, " ")
    .trim();
}

function splitSpeechText(text, limit = 180) {
  const cleanText = prepareSpeechText(text);
  if (!cleanText) return [];

  const chunks = [];
  const sentences = cleanText.split(/(?<=[.!?])\s+/);
  for (const sentence of sentences) {
    if (sentence.length <= limit) {
      chunks.push(sentence);
      continue;
    }
    const words = sentence.split(" ");
    let chunk = "";
    for (const word of words) {
      const candidate = chunk ? `${chunk} ${word}` : word;
      if (chunk && candidate.length > limit) {
        chunks.push(chunk);
        chunk = word;
      } else {
        chunk = candidate;
      }
    }
    if (chunk) chunks.push(chunk);
  }
  return chunks;
}

function playNextSpeechChunk(generation) {
  if (generation !== speechGeneration || !speechQueue.length) {
    return;
  }

  const chunk = speechQueue.shift();
  const utterance = new SpeechSynthesisUtterance(chunk);
  utterance.voice = getJarvisVoice();
  utterance.lang = "en-GB";
  utterance.rate = 0.92;
  utterance.pitch = 0.82;
  utterance.volume = 1;
  utterance.onend = () => playNextSpeechChunk(generation);
  utterance.onerror = () => playNextSpeechChunk(generation);
  window.speechSynthesis.speak(utterance);
}

function speak(text) {
  if (!("speechSynthesis" in window)) return;
  speechGeneration += 1;
  const generation = speechGeneration;
  window.speechSynthesis.cancel();
  speechQueue = splitSpeechText(text);
  playNextSpeechChunk(generation);
}

function updateClock() {
  clock.textContent = new Date().toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit"
  });
}

function addMessage(text, role) {
  const article = document.createElement("article");
  article.className = `message ${role}`;
  const avatar = document.createElement("div");
  avatar.className = "avatar";
  avatar.textContent = role === "user" ? "YOU" : "J";
  const content = document.createElement("div");
  const speaker = document.createElement("p");
  speaker.className = "speaker";
  speaker.textContent = role === "user" ? "USER" : "JARVIS";
  const body = document.createElement("p");
  body.textContent = text;
  content.append(speaker, body);
  article.append(avatar, content);
  messages.append(article);
  messages.scrollTop = messages.scrollHeight;
  if (role === "jarvis") speak(text);
}

function setBusy(busy) {
  sendButton.disabled = busy;
  input.disabled = busy;
  feedback.textContent = busy ? "PROCESSING REQUEST..." : "LOCAL SECURE SESSION // READY";
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = input.value.trim();
  if (!message) return;

  addMessage(message, "user");
  input.value = "";
  setBusy(true);

  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Request failed.");
    addMessage(data.reply, "jarvis");
  } catch (error) {
    addMessage(error.message, "jarvis");
  } finally {
    setBusy(false);
    input.focus();
  }
});

if ("SpeechRecognition" in window || "webkitSpeechRecognition" in window) {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  micButton.addEventListener("click", () => {
    const recognition = new Recognition();
    recognition.lang = "en-US";
    recognition.interimResults = false;
    recognition.onstart = () => {
      feedback.textContent = "LISTENING...";
      micButton.textContent = "LIVE";
    };
    recognition.onresult = (event) => {
      input.value = event.results[0][0].transcript;
      form.requestSubmit();
    };
    recognition.onerror = () => {
      feedback.textContent = "VOICE INPUT UNAVAILABLE";
    };
    recognition.onend = () => {
      micButton.textContent = "MIC";
      feedback.textContent = "LOCAL SECURE SESSION // READY";
    };
    recognition.start();
  });
} else {
  micButton.hidden = true;
}

window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  installPrompt = event;
  installButton.hidden = false;
});

installButton.addEventListener("click", async () => {
  if (!installPrompt) return;
  installPrompt.prompt();
  await installPrompt.userChoice;
  installPrompt = null;
  installButton.hidden = true;
});

window.addEventListener("appinstalled", () => {
  installButton.hidden = true;
});

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/static/sw.js", { updateViaCache: "none" });
}

updateClock();
setInterval(updateClock, 1000);
