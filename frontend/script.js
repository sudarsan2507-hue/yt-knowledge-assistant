// --- SAFE INITIALIZATION BLOCK ---
// STRICT LOCAL DEVELOPMENT CONFIGURATION
const API_BASE = 'http://127.0.0.1:8000';

// Wait for DOM
document.addEventListener('DOMContentLoaded', () => {
    if (window.lucide) {
        lucide.createIcons();
    }
    console.log(`System Initialized: Anime Mode Active | Backend: ${API_BASE}`);

    // Initial Health Check
    checkBackendHealth();
    // Poll every 5 seconds
    setInterval(checkBackendHealth, 5000);
});

let isBackendOnline = false;
// Tracks the currently loaded video so Q&A is scoped to it.
let currentVideoId = null;
// Captured on-screen frames (image + timestamp + text) for per-frame chat.
let currentVisuals = [];

async function checkBackendHealth() {
    const statusBadge = document.getElementById('connectionStatus');
    const statusText = document.getElementById('statusText');
    const icon = statusBadge.querySelector('i');

    try {
        const res = await fetch(`${API_BASE}/health`);
        if (res.ok) {
            isBackendOnline = true;
            statusBadge.className = 'status-badge connected';
            statusText.innerText = "ONLINE";
            icon.setAttribute('data-lucide', 'wifi');
        } else {
            throw new Error("Not OK");
        }
    } catch (e) {
        isBackendOnline = false;
        statusBadge.className = 'status-badge disconnected';
        statusText.innerText = "OFFLINE";
        icon.setAttribute('data-lucide', 'wifi-off');
    }

    if (window.lucide) lucide.createIcons();
}

async function processVideo() {
    const urlInput = document.getElementById('videoUrl');
    const url = urlInput.value.trim();
    const languageSelect = document.getElementById('languageSelect');
    const languageMode = languageSelect ? languageSelect.value : 'original';
    const visualsToggle = document.getElementById('analyzeVisuals');
    const analyzeVisuals = visualsToggle ? visualsToggle.checked : false;

    if (!isBackendOnline) {
        // Show styled error message for offline
        const errContainer = document.getElementById('errorContainer');
        const errText = document.getElementById('errorText');

        errText.innerText = "BACKEND OFFLINE! Ensure 'uvicorn backend.app:app --reload' is running on port 8000.";
        errContainer.style.display = 'flex';
        if (window.lucide) lucide.createIcons();
        return;
    }

    if (!url) {
        alert("Please enter a URL first!");
        return;
    }

    // UI Updates
    setLoading(true);

    try {
        const endpoint = `${API_BASE}/process_video`;
        const payload = { url: url, language_mode: languageMode, analyze_visuals: analyzeVisuals };

        console.group("Process Video Debug Logs");
        console.log(`[Frontend] Target Endpoint: ${endpoint}`);
        console.log(`[Frontend] HTTP Method: POST`);
        console.log(`[Frontend] Request Headers: Content-Type: application/json`);
        console.log(`[Frontend] Payload:`, JSON.stringify(payload));

        const response = await fetch(endpoint, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify(payload)
        });

        console.log(`[Frontend] Response Received`);
        console.log(`[Frontend] HTTP Status: ${response.status}`);
        console.log(`[Frontend] Status Text: ${response.statusText}`);

        // Get raw text first for debugging
        const responseText = await response.text();
        console.log(`[Frontend] Raw Response Body:`, responseText);
        console.groupEnd();

        if (!response.ok) {
            let errorMessage = `Server Error: ${response.status} ${response.statusText}`;
            try {
                const errorJson = JSON.parse(responseText);
                if (errorJson.detail) errorMessage = errorJson.detail;
                if (errorJson.error) errorMessage = errorJson.error;
            } catch (e) {
                // If not JSON, use the raw text (truncated if too long)
                errorMessage = responseText.substring(0, 100) || errorMessage;
            }
            throw new Error(errorMessage);
        }

        let data;
        try {
            data = JSON.parse(responseText);
        } catch (e) {
            throw new Error(`Failed to parse success JSON: ${e.message}`);
        }

        console.log(`[Frontend] Parsed Data:`, data);

        if (data.error) throw new Error(data.error);

        // Remember which video this is so questions are scoped to it.
        currentVideoId = data.video_id || null;

        renderResults(data);

    } catch (error) {
        console.error("[Frontend] Processing failed:", error);
        console.groupEnd(); // Ensure group is closed if error occurred

        // Show styled error message
        const errContainer = document.getElementById('errorContainer');
        const errText = document.getElementById('errorText');

        errText.innerText = error.message;
        errContainer.style.display = 'flex';

        // Hide results if they were open
        document.getElementById('resultsArea').style.display = 'none';

        if (window.lucide) lucide.createIcons();

    } finally {
        setLoading(false);
    }
}

async function sendChat() {
    const input = document.getElementById('chatInput');
    const box = document.getElementById('chatBox');
    const txt = input.value.trim();

    if (!isBackendOnline) {
        addMessage("Cannot send message: BACKEND OFFLINE", 'ai');
        return;
    }

    if (!txt) return;

    // Append User Msg
    addMessage(txt, 'user');
    input.value = '';

    // Disable input temporarily
    const btn = document.getElementById('chatBtn');
    btn.disabled = true;

    try {
        const response = await fetch(`${API_BASE}/ask`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ question: txt, video_id: currentVideoId })
        });

        if (!response.ok) {
            const errorData = await response.json().catch(() => ({}));
            throw new Error(errorData.error || `Server ${response.status}: ${response.statusText}`);
        }

        const data = await response.json();
        addMessage(data.answer, 'ai');

    } catch (e) {
        console.error("Chat Error:", e);
        addMessage(`Error: ${e.message}`, 'ai');
    } finally {
        btn.disabled = false;
    }
}

// --- HELPER FUNCTIONS ---

function setLoading(isLoading) {
    const btn = document.getElementById('processBtn');
    const indicator = document.getElementById('loadingState');

    if (isLoading) {
        btn.disabled = true;
        btn.innerText = "WAIT...";
        indicator.style.display = 'block';
        startFactRotation();
    } else {
        btn.disabled = false;
        btn.innerText = "GO!";
        indicator.style.display = 'none';
        stopFactRotation();
    }
}

function renderResults(data) {
    document.getElementById('resultsArea').style.display = 'block';
    document.getElementById('videoTitle').innerText = data.title || "Unknown Title";
    document.getElementById('mainSummary').innerText = data.summary || "No summary provided.";

    const container = document.getElementById('topicsContainer');
    container.innerHTML = '';

    if (data.topics && Array.isArray(data.topics)) {
        data.topics.forEach(t => {
            let subHtml = t.subtopics.map(s => `
                <div class="subtopic">
                    <strong>${s.name}</strong><br>
                    <span style="font-size: 0.9rem; opacity: 0.8;">${s.summary}</span>
                </div>
            `).join('');

            const el = document.createElement('div');
            el.className = 'topic-item';
            el.innerHTML = `
                <div class="topic-header">
                    <i data-lucide="star" width="16"></i> ${t.title}
                </div>
                <div class="subtopic-list">${subHtml}</div>
            `;
            container.appendChild(el);
        });
    }

    // Render On-Screen Text (visuals) panel: image + timestamp tag + text +
    // a mini-chat scoped to that specific moment.
    const visualSection = document.getElementById('visualSection');
    const visualBox = document.getElementById('visualBox');
    currentVisuals = (data.visual && Array.isArray(data.visual)) ? data.visual : [];
    if (currentVisuals.length > 0) {
        visualBox.innerHTML = currentVisuals.map((v, i) => `
            <div class="visual-item">
                <div class="visual-media">
                    ${v.image ? `<img class="visual-img" src="${v.image}" alt="frame at ${v.time}">` : ''}
                    <span class="visual-time">${v.time}</span>
                </div>
                <pre class="visual-text">${escapeHtml(v.text)}</pre>
                <div class="frame-chat">
                    <div class="frame-chat-box" id="frameChat-${i}"></div>
                    <div class="frame-chat-input">
                        <input type="text" id="frameInput-${i}"
                            placeholder="Ask about this moment..."
                            onkeydown="if(event.key==='Enter'){askFrame(${i})}">
                        <button onclick="askFrame(${i})">Ask</button>
                    </div>
                </div>
            </div>
        `).join('');
        visualSection.style.display = 'block';
    } else {
        visualSection.style.display = 'none';
    }

    // Render Transcript
    const tBox = document.getElementById('transcriptBox');
    if (data.transcript) {
        tBox.innerHTML = data.transcript.map(s =>
            `<div style="margin-bottom: 0.5rem;"><span style="color: var(--anime-yellow);">${s.time}</span> ${s.text}</div>`
        ).join('');
    }

    if (window.lucide) {
        lucide.createIcons();
    } else {
        console.warn("Lucide library not loaded. Icons will not display.");
    }

    // Scroll to results
    document.getElementById('resultsArea').scrollIntoView({ behavior: 'smooth' });
}

function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str == null ? '' : String(str);
    return div.innerHTML;
}

// Per-frame chat: ask a question focused on one on-screen moment.
async function askFrame(i) {
    const v = currentVisuals[i];
    if (!v) return;
    const input = document.getElementById(`frameInput-${i}`);
    const box = document.getElementById(`frameChat-${i}`);
    const q = (input.value || '').trim();
    if (!q) return;

    if (!isBackendOnline) {
        appendFrameMsg(box, "Backend offline.", 'ai');
        return;
    }

    appendFrameMsg(box, q, 'user');
    input.value = '';

    try {
        const res = await fetch(`${API_BASE}/ask`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                question: q,
                video_id: currentVideoId,
                focus: `${v.time} ${v.text}`
            })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || `Server ${res.status}`);
        appendFrameMsg(box, data.answer, 'ai');
    } catch (e) {
        appendFrameMsg(box, `Error: ${e.message}`, 'ai');
    }
}

function appendFrameMsg(box, text, sender) {
    const d = document.createElement('div');
    d.className = `frame-msg ${sender}`;
    d.innerHTML = sender === 'ai'
        ? `<strong>AI:</strong> ${escapeHtml(text).replace(/\n/g, '<br>')}`
        : escapeHtml(text);
    box.appendChild(d);
    box.scrollTop = box.scrollHeight;
}

function addMessage(text, sender) {
    const box = document.getElementById('chatBox');
    const div = document.createElement('div');
    div.className = `msg ${sender}`;

    // Allow basic bold formatting (text is escaped first to prevent XSS)
    div.innerHTML = sender === 'ai'
        ? `<strong>AI Buddy:</strong> ${escapeHtml(text).replace(/\n/g, '<br>')}`
        : escapeHtml(text);

    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
}

let factInterval;
const FACTS = [
    "AI Fact: Whisper uses 1.55 billion parameters! (Wait, I'm using base model...)",
    "Did you know? YouTube uploads 500 hours of video every minute.",
    "Processing vectors... normalizing tensors... eating RAM...",
    "Hold tight! Generating knowledge from chaos.",
    "Almost there! Just connecting the neural dots."
];

function startFactRotation() {
    const txt = document.querySelector('.loading-text');
    let i = 0;
    factInterval = setInterval(() => {
        txt.innerText = FACTS[i % FACTS.length];
        i++;
    }, 3000);
}

function stopFactRotation() {
    clearInterval(factInterval);
    document.querySelector('.loading-text').innerText = "WORKING ON IT... (~´･_･`)~";
}

function toggleTranscript() {
    const box = document.getElementById('transcriptBox');
    box.style.display = box.style.display === 'none' ? 'block' : 'none';
}
