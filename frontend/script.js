// --- SAFE INITIALIZATION BLOCK ---
// The API is always same-origin (this page is served BY the backend), so
// derive the base URL from wherever the page was actually loaded instead of
// hardcoding 127.0.0.1. A hardcoded loopback address breaks in two ways once
// the app is reached through anything other than localhost directly:
//   1. Mixed content: an HTTPS tunnel/forward page cannot fetch a plain-HTTP
//      URL -- browsers block it outright.
//   2. Wrong host: "127.0.0.1" from a remote viewer's browser means THEIR
//      machine, not the server -- so even over HTTP it would still fail.
// window.location.origin is always correct: http://127.0.0.1:8000 locally,
// https://<forwarded-id>-8000... through a VS Code port-forward/tunnel, etc.
const API_BASE = window.location.origin;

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

    initSpotlightBorder();
    onUrlInput();   // sync the clear-button visibility if the field is pre-filled (e.g. browser autofill)
});

// --- URL FIELD: clear button + one-tap paste ---

function onUrlInput() {
    const input = document.getElementById('videoUrl');
    const clearBtn = document.getElementById('urlClearBtn');
    if (!input || !clearBtn) return;
    clearBtn.style.display = input.value.trim() ? 'flex' : 'none';
}

function clearUrl() {
    const input = document.getElementById('videoUrl');
    input.value = '';
    onUrlInput();
    input.focus();
}

async function pasteUrl() {
    const input = document.getElementById('videoUrl');
    try {
        const text = await navigator.clipboard.readText();
        if (text) {
            input.value = text.trim();
            onUrlInput();
            input.focus();
        }
    } catch (e) {
        // Clipboard permission denied or unavailable (e.g. insecure context) --
        // fall back to just focusing the field so the user can paste manually.
        console.warn('Clipboard read unavailable:', e.message);
        input.focus();
    }
}

// Spotlight-border: the console card's border glow tracks the cursor via
// CSS custom properties (--mx/--my), read by a radial-gradient mask in CSS.
function initSpotlightBorder() {
    const card = document.getElementById('consoleCard');
    if (!card) return;
    card.addEventListener('pointermove', (e) => {
        const rect = card.getBoundingClientRect();
        const x = ((e.clientX - rect.left) / rect.width) * 100;
        const y = ((e.clientY - rect.top) / rect.height) * 100;
        card.style.setProperty('--mx', `${x}%`);
        card.style.setProperty('--my', `${y}%`);
    });
}

let isBackendOnline = false;
// Tracks the currently loaded video so Q&A is scoped to it.
let currentVideoId = null;
// Captured on-screen frames (image + timestamp + text) for per-frame chat.
let currentVisuals = [];

async function checkBackendHealth() {
    const statusBadge = document.getElementById('connectionStatus');
    const statusText = document.getElementById('statusText');
    // Match by [data-lucide], not the `i` tag: after the first render the
    // icon element becomes an <svg> (both our renderer and the real Lucide
    // library replace it permanently), so an `i`-only selector would find
    // nothing on every poll after the first and throw on the next line.
    const icon = statusBadge.querySelector('[data-lucide]');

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
        const errContainer = document.getElementById('errorContainer');
        const errText = document.getElementById('errorText');
        errText.innerText = "Please paste a YouTube link first.";
        errContainer.style.display = 'flex';
        if (window.lucide) lucide.createIcons();
        return;
    }

    // UI Updates
    setLoading(true);

    try {
        const endpoint = `${API_BASE}/process_video`;
        const payload = { url: url, language_mode: languageMode, analyze_visuals: analyzeVisuals };

        // This POST returns almost immediately (a job id, not the result) --
        // the backend runs the actual processing in a background thread.
        // See pollJobUntilDone() below for why this matters.
        const response = await fetch(endpoint, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });

        const responseText = await response.text();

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
            throw new Error(`Failed to parse response: ${e.message}`);
        }

        if (data.error) throw new Error(data.error);
        if (!data.job_id) throw new Error('Server did not return a job id.');

        const result = await pollJobUntilDone(data.job_id);

        // Remember which video this is so questions are scoped to it.
        currentVideoId = result.video_id || null;

        renderResults(result);

    } catch (error) {
        console.error("[Frontend] Processing failed:", error);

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

// --- Async job polling ---
//
// process_video hands back a job_id immediately; the real work happens in a
// background thread server-side. Polling here in short, fast requests is
// what actually fixes long-processing 504s through proxies/tunnels -- no
// single HTTP connection has to survive the full multi-minute duration
// anymore, only these quick status checks do.

const JOB_POLL_INTERVAL_MS = 2000;
const JOB_POLL_TIMEOUT_MS = 10 * 60 * 1000;   // 10 min safety cap, well above worst-case processing time

function pollJobUntilDone(jobId) {
    return new Promise((resolve, reject) => {
        const startedAt = Date.now();

        const tick = async () => {
            if (Date.now() - startedAt > JOB_POLL_TIMEOUT_MS) {
                reject(new Error('Processing is taking unusually long. Please try again.'));
                return;
            }
            try {
                const res = await fetch(`${API_BASE}/job_status/${jobId}`);
                if (res.status === 404) {
                    reject(new Error('Job not found (the server may have restarted). Please try again.'));
                    return;
                }
                if (!res.ok) throw new Error(`Status check failed: ${res.status}`);

                const job = await res.json();

                if (job.status === 'done') {
                    resolve(job.result);
                } else if (job.status === 'error') {
                    reject(new Error(job.error || 'Processing failed.'));
                } else {
                    // 'queued' or 'processing' -- keep polling
                    setTimeout(tick, JOB_POLL_INTERVAL_MS);
                }
            } catch (e) {
                // A single failed poll (transient network hiccup) shouldn't
                // kill the whole flow -- retry rather than aborting outright.
                console.warn('Poll attempt failed, retrying:', e.message);
                setTimeout(tick, JOB_POLL_INTERVAL_MS);
            }
        };

        tick();
    });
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

    const emptyState = document.getElementById('emptyState');

    // Set via innerHTML (not innerText) so the button's arrow icon survives
    // the swap instead of being permanently wiped on the first loading cycle.
    if (isLoading) {
        btn.disabled = true;
        btn.innerHTML = 'WAIT...';
        indicator.style.display = 'block';
        if (emptyState) emptyState.style.display = 'none';   // clear the empty state while working
        startFactRotation();
    } else {
        btn.disabled = false;
        btn.innerHTML = 'GO! <i data-lucide="arrow-right"></i>';
        indicator.style.display = 'none';
        stopFactRotation();
        if (window.lucide) lucide.createIcons();   // re-render the restored icon
    }
}

function renderResults(data) {
    document.getElementById('resultsArea').style.display = 'block';
    document.getElementById('videoTitle').innerText = data.title || "Unknown Title";
    document.getElementById('mainSummary').innerText = data.summary || "No summary provided.";

    const container = document.getElementById('topicsContainer');
    container.innerHTML = '';

    if (data.topics && Array.isArray(data.topics)) {
        data.topics.forEach((t, ti) => {
            let subHtml = t.subtopics.map(s => `
                <div class="subtopic">
                    <strong>${s.name}</strong><br>
                    <span style="font-size: 0.9rem; opacity: 0.8;">${s.summary}</span>
                </div>
            `).join('');

            const el = document.createElement('div');
            el.className = 'topic-item';
            el.style.setProperty('--i', ti);   // stagger entry animation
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
    const visualMessage = data.visual_message || null;
    const visualStatus = data.visual_status || null;

    if (currentVisuals.length > 0 || visualMessage) {
        // Status line: always tell the user whether this video can show images.
        const statusClass = visualStatus === 'ok' ? 'visual-status ok' : 'visual-status warn';
        const statusHtml = visualMessage
            ? `<div class="${statusClass}">${escapeHtml(visualMessage)}</div>`
            : '';

        const cardsHtml = currentVisuals.map((v, i) => `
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

        visualBox.innerHTML = statusHtml + cardsHtml;
        visualSection.style.display = 'block';
    } else {
        visualSection.style.display = 'none';
    }

    // Render Transcript
    const tBox = document.getElementById('transcriptBox');
    if (data.transcript) {
        tBox.innerHTML = data.transcript.map(s =>
            `<div style="margin-bottom: 0.5rem;"><span style="color: var(--yellow); font-family: var(--font-mono);">${s.time}</span> ${s.text}</div>`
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

// Fallback filler shown if the news fetch hasn't landed yet (or fails) --
// the loading state never depends on the network to have *something* to show.
const FALLBACK_FACTS = [
    "Processing vectors... normalizing tensors... eating RAM...",
    "Hold tight! Generating knowledge from chaos.",
    "Almost there! Just connecting the neural dots."
];

// Real tech headlines, fetched once and cached for the session. Source:
// Hacker News' Algolia API (hn.algolia.com) -- free, no API key, tech-only.
let techHeadlines = [];
let techHeadlinesFetched = false;

async function fetchTechHeadlines() {
    if (techHeadlinesFetched) return;   // fetch once per page load, not per click
    techHeadlinesFetched = true;
    try {
        const res = await fetch('https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=12');
        if (!res.ok) throw new Error(`HN API ${res.status}`);
        const data = await res.json();
        techHeadlines = (data.hits || [])
            .map(h => h.title)
            .filter(Boolean)
            .map(t => `📰 ${t}`);
    } catch (e) {
        console.warn('Tech headlines unavailable, using fallback filler:', e.message);
        techHeadlines = [];
    }
}

function startFactRotation() {
    const txt = document.querySelector('.loading-text');
    // Kick off (or reuse) the headline fetch; rotation itself never waits on it.
    fetchTechHeadlines();

    let i = 0;
    factInterval = setInterval(() => {
        const pool = techHeadlines.length ? techHeadlines : FALLBACK_FACTS;
        // Crossfade instead of a continuous bounce -- reads cleanly even
        // when a real headline is much longer than the placeholder facts.
        txt.classList.add('is-swapping');
        setTimeout(() => {
            txt.innerText = pool[i % pool.length];
            i++;
            txt.classList.remove('is-swapping');
        }, 220);
    }, 3400);
}

function stopFactRotation() {
    clearInterval(factInterval);
    const txt = document.querySelector('.loading-text');
    txt.classList.remove('is-swapping');
    txt.innerText = "WORKING ON IT... (~´･_･`)~";
}

function toggleTranscript() {
    const box = document.getElementById('transcriptBox');
    box.style.display = box.style.display === 'none' ? 'block' : 'none';
}
