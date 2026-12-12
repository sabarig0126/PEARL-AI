
document.addEventListener("DOMContentLoaded", () => {
    const $ = id => document.getElementById(id);

    const messagesBox = $("chatMessages");
    const input = $("messageInput");
    const sendButton = $("sendButton");
    const welcome = $("welcomeScreen");
    const typing = $("typingIndicator");
    const historyList = $("historyList");

    const sidebar = $("sidebar");
    const menuButton = $("menuButton");
    const mobileOverlay = $("mobileOverlay");
    const sidebarCloseButton = $("sidebarCloseButton");

    const newChatButton = $("newChatButton");
    const aboutButton = $("aboutButton");
    const aboutModal = $("aboutModal");
    const closeAbout = $("closeAbout");

    if (!messagesBox || !input || !sendButton) {
        console.error("Pearl AI: Required elements are missing.");
        return;
    }

    const csrfToken =
        document.querySelector('meta[name="csrf-token"]')?.content || "";

    const MAX_IMAGES = 3;
    const MAX_IMAGE_SIZE = 5 * 1024 * 1024;
    const MAX_PDF_SIZE = 8 * 1024 * 1024;

    const ALLOWED_TYPES = [
        "image/jpeg",
        "image/png",
        "image/webp"
    ];

    let chats = [];
    let editingMessageIndex = null;
    let activeChatId = null;
    let pendingImages = [];
    let pendingPDF = null;
    let pendingImageAction = null;
    let conversationLoadToken = 0;
    let pendingDeleteChatId = null;


    const composer = input.parentElement;
    const SpeechRecognitionAPI = window.SpeechRecognition || window.webkitSpeechRecognition;
    let recognition = null;
    let isListening = false;
    let activeUtterance = null;

    const VOICE_LANGUAGES = [
        { value: "en-IN", label: "English" },
        { value: "ta-IN", label: "தமிழ்" },
        { value: "hi-IN", label: "हिन्दी" },
        { value: "te-IN", label: "తెలుగు" },
        { value: "ml-IN", label: "മലയാളം" },
        { value: "kn-IN", label: "ಕನ್ನಡ" }
    ];

    function languageForText(text) {
        const value = String(text || "");
        if (/[\u0B80-\u0BFF]/.test(value)) return "ta-IN";
        if (/[\u0900-\u097F]/.test(value)) return "hi-IN";
        if (/[\u0C00-\u0C7F]/.test(value)) return "te-IN";
        if (/[\u0D00-\u0D7F]/.test(value)) return "ml-IN";
        if (/[\u0C80-\u0CFF]/.test(value)) return "kn-IN";
        return "en-IN";
    }

    function stopSpeaking() {
        if ("speechSynthesis" in window) window.speechSynthesis.cancel();
        activeUtterance = null;
        document.querySelectorAll(".response-action-speak").forEach(button => {
            button.title = "Listen to response";
            button.setAttribute("aria-label", "Listen to response");
            button.textContent = "🔊";
        });
    }

    function speakText(text, button) {
        if (!("speechSynthesis" in window)) {
            alert("Text-to-speech is not supported in this browser. Try Chrome or Edge.");
            return;
        }
        if (window.speechSynthesis.speaking && activeUtterance) {
            stopSpeaking();
            if (button) return;
        }
        const cleanText = String(text || "")
            .replace(/```[\s\S]*?```/g, " Code block omitted. ")
            .replace(/!\[[^\]]*\]\([^)]*\)/g, " Image. ")
            .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
            .replace(/[#>*_`~|]/g, " ")
            .replace(/\s+/g, " ")
            .trim();
        if (!cleanText) return;
        stopSpeaking();
        const utterance = new SpeechSynthesisUtterance(cleanText);
        utterance.lang = languageForText(cleanText);
        utterance.rate = 1;
        utterance.onend = () => { activeUtterance = null; if (button) { button.textContent = "🔊"; button.title = "Listen to response"; } };
        utterance.onerror = () => { activeUtterance = null; if (button) { button.textContent = "🔊"; button.title = "Listen to response"; } };
        activeUtterance = utterance;
        if (button) { button.textContent = "⏹"; button.title = "Stop speaking"; }
        window.speechSynthesis.speak(utterance);
    }

    function setupVoiceInput() {
        const languageSelect = document.createElement("select");
        languageSelect.className = "voice-language-select";
        languageSelect.id = "voiceLanguageSelect";
        languageSelect.setAttribute("aria-label", "Voice input language");
        languageSelect.title = "Choose the language you are speaking";
        VOICE_LANGUAGES.forEach(language => {
            const option = document.createElement("option");
            option.value = language.value;
            option.textContent = language.label;
            languageSelect.appendChild(option);
        });
        composer.insertBefore(languageSelect, sendButton);

        const micButton = document.createElement("button");
        micButton.type = "button";
        micButton.className = "voice-input-button";
        micButton.textContent = "🎙";
        micButton.title = "Speak your message";
        micButton.setAttribute("aria-label", "Speak your message");
        micButton.setAttribute("aria-pressed", "false");
        composer.insertBefore(micButton, sendButton);

        if (!SpeechRecognitionAPI) {
            micButton.title = "Voice typing is not supported in this browser. Try the latest Chrome or Edge.";
            micButton.addEventListener("click", () => {
                alert("Voice typing is not supported in this browser. Please use the latest Chrome or Edge.");
            });
            return;
        }

        let voiceChatId = null;
        let renderingVoiceTranscript = false;

        const resetMicButton = () => {
            isListening = false;
            micButton.classList.remove("listening");
            micButton.textContent = "🎙";
            micButton.title = "Speak your message";
            micButton.setAttribute("aria-label", "Speak your message");
            micButton.setAttribute("aria-pressed", "false");
        };

        const renderTranscript = (spokenText, sessionBase) => {
            const base = String(sessionBase || "").trimEnd();
            const spoken = String(spokenText || "").trim();
            renderingVoiceTranscript = true;
            input.value = [base, spoken].filter(Boolean).join(base && spoken ? " " : "");
            input.style.height = "auto";
            input.style.height = `${Math.min(input.scrollHeight, 150)}px`;
            input.dispatchEvent(new Event("input", { bubbles: true }));
            renderingVoiceTranscript = false;
        };

        // If the user edits the composer while recognition is running, stop that
        // session immediately. This prevents a later browser result from restoring
        // words the user has just deleted or changed.
        input.addEventListener("input", () => {
            if (isListening && !renderingVoiceTranscript && recognition) {
                recognition.stop();
            }
        });

        languageSelect.addEventListener("change", () => {
            if (isListening && recognition) recognition.stop();
        });

        micButton.addEventListener("click", () => {
            if (isListening) {
                if (recognition) recognition.stop();
                return;
            }
            if (getActiveChat()?.isThinking) return;
            if (!window.isSecureContext) {
                alert("Voice input requires a secure connection. Open PEARL AI using HTTPS or http://localhost.");
                return;
            }

            // Create a fresh SpeechRecognition instance for every recording. Some
            // browsers can retain a previous result list when the same instance is
            // restarted; a new instance prevents old transcript text from returning.
            const sessionRecognition = new SpeechRecognitionAPI();
            recognition = sessionRecognition;
            sessionRecognition.lang = languageSelect.value;
            sessionRecognition.continuous = true;
            sessionRecognition.interimResults = true;

            const sessionBase = input.value || "";
            voiceChatId = getActiveChat()?.id ?? null;

            sessionRecognition.onstart = () => {
                if (recognition !== sessionRecognition) return;
                isListening = true;
                micButton.classList.add("listening");
                micButton.textContent = "⏹";
                micButton.title = "Stop voice typing";
                micButton.setAttribute("aria-label", "Stop voice typing");
                micButton.setAttribute("aria-pressed", "true");
            };

            sessionRecognition.onresult = event => {
                if (recognition !== sessionRecognition) return;
                if ((getActiveChat()?.id ?? null) !== voiceChatId) {
                    sessionRecognition.stop();
                    return;
                }

                // Rebuild from this session's current result list instead of
                // appending deltas. This avoids replaying prior words/results.
                const pieces = [];
                for (let i = 0; i < event.results.length; i++) {
                    const result = event.results[i];
                    const transcript = result?.[0]?.transcript || "";
                    if (transcript) pieces.push(transcript);
                }
                const currentTranscript = pieces.join(" ").replace(/\s+/g, " ").trim();
                renderTranscript(currentTranscript, sessionBase);
            };

            sessionRecognition.onerror = event => {
                if (recognition !== sessionRecognition) return;
                console.warn("Voice input error:", event.error);
                const messages = {
                    "not-allowed": "Microphone permission was denied. Allow microphone access for this site in Chrome settings, then reload PEARL AI.",
                    "service-not-allowed": "The browser speech recognition service is unavailable or blocked. Try the latest Chrome or Edge over HTTPS or localhost.",
                    "audio-capture": "No microphone was found. Check that your microphone is connected and selected in Chrome.",
                    "network": "Speech recognition could not connect to the browser speech service. Check your internet connection and try again.",
                    "no-speech": "No speech was detected. Please try speaking a little louder.",
                    "language-not-supported": "This speech recognition language is not supported by your browser. Try another language.",
                    "aborted": ""
                };
                if (event.error !== "aborted") {
                    alert(messages[event.error] || `Voice input failed (${event.error}). Please try again.`);
                }
            };

            sessionRecognition.onend = () => {
                if (recognition !== sessionRecognition) return;
                resetMicButton();
                // Keep the visible input exactly as it is; the next session takes
                // a fresh snapshot of the user's current (possibly edited) text.
                recognition = null;
                voiceChatId = null;
            };

            // Mark as starting/listening immediately. Some browsers fire onstart
            // asynchronously, and the user may click Stop before that event.
            isListening = true;
            micButton.classList.add("listening");
            micButton.textContent = "⏹";
            micButton.title = "Stop voice typing";
            micButton.setAttribute("aria-label", "Stop voice typing");
            micButton.setAttribute("aria-pressed", "true");

            try {
                sessionRecognition.start();
            } catch (error) {
                console.warn("Could not start voice recognition:", error);
                if (recognition === sessionRecognition) {
                    recognition = null;
                    resetMicButton();
                }
                alert("Could not start the microphone. Reload the page and check Chrome's microphone permission.");
            }
        });
    }
    setupVoiceInput();

    // ==========================================
    // UTILITIES
    // ==========================================

    function createId() {
        if (window.crypto?.randomUUID) {
            return window.crypto.randomUUID();
        }

        return Date.now().toString(36) +
            Math.random().toString(36).slice(2);
    }

    function readFileAsDataURL(file) {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();

            reader.onload = () => resolve(reader.result);
            reader.onerror = () => reject(
                new Error("Unable to read file.")
            );

            reader.readAsDataURL(file);
        });
    }

    function scrollToBottom() {
        requestAnimationFrame(() => {
            messagesBox.scrollTop = messagesBox.scrollHeight;
        });
    }

    function getActiveChat() {
        return chats.find(chat => chat.id === activeChatId);
    }

    function closeSidebar() {
        sidebar?.classList.remove("active", "open");
        document.querySelector(".app-container")?.classList.remove("sidebar-open");
        mobileOverlay?.classList.remove("active", "show");
        menuButton?.setAttribute("aria-expanded", "false");
        menuButton?.setAttribute("aria-label", "Open menu");
    }

    // ==========================================
    // AI IMAGE INTENT DETECTION
    // ==========================================

    async function detectImageTask(text, hasUploadedImage) {
        try {
            const response = await fetch("/detect-intent", {
                method: "POST",

                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfToken
                },

                credentials: "same-origin",

                body: JSON.stringify({
                    message: text,
                    has_uploaded_image: hasUploadedImage
                })
            });

            if (response.status === 401 || response.redirected) {
                location.href = "/login";

                return {
                    isImageGeneration: false,
                    isImageEditing: false,
                    imagePrompt: text.trim()
                };
            }

            if (!response.ok) {
                throw new Error("Intent detection failed.");
            }

            const data = await response.json();

            const intent = [
                "chat",
                "generate",
                "edit"
            ].includes(data.intent)
                ? data.intent
                : "chat";

            return {
                isImageGeneration:
                    intent === "generate" && !hasUploadedImage,

                isImageEditing:
                    intent === "edit" && hasUploadedImage,

                imagePrompt: text.trim()
            };

        } catch (error) {
            console.error("Intent detection error:", error);

            // Safe fallback: normal chat
            return {
                isImageGeneration: false,
                isImageEditing: false,
                imagePrompt: text.trim()
            };
        }
    }

    // ==========================================
    // DATABASE
    // ==========================================

    async function loadChats() {
        try {
            const response = await fetch("/api/conversations", {
                credentials: "same-origin"
            });

            if (response.status === 401 || response.redirected) {
                location.href = "/login";
                return;
            }

            if (!response.ok) {
                throw new Error("Unable to load conversations.");
            }

            const data = await response.json();

            chats = (data.conversations || []).map(chat => ({
                id: String(chat.id),
                serverId: Number(chat.id),
                title: chat.title || "New Conversation",
                isPinned: Boolean(chat.is_pinned),
                messages: [],
                messagesLoaded: false,
                loadingMessages: false,
                isThinking: false,
                createdAt: Date.parse(chat.created_at) || Date.now()
            }));

            activeChatId = null;
            render();

        } catch (error) {
            console.error("Load chats:", error);
            render();
        }
    }

    async function loadConversation(id) {
        const chat = chats.find(item => item.id === String(id));
        if (!chat) return;

        activeChatId = chat.id;
        pendingDeleteChatId = null;
        renderHistory();

        // Keep already-loaded conversations in memory. Switching back is instant.
        if (chat.messagesLoaded) {
            renderMessages();
            return;
        }
        if (chat.loadingMessages) return;

        const requestToken = ++conversationLoadToken;
        chat.loadingMessages = true;
        renderMessages();

        try {
            const response = await fetch(
                `/api/conversations/${encodeURIComponent(chat.serverId || chat.id)}`,
                { credentials: "same-origin" }
            );
            if (response.status === 401 || response.redirected) {
                location.href = "/login";
                return;
            }
            if (!response.ok) throw new Error("Conversation not found.");

            const data = await response.json();
            if (requestToken !== conversationLoadToken || activeChatId !== chat.id) return;

            chat.serverId = Number(data.id);
            chat.title = data.title || "New Conversation";
            chat.isPinned = Boolean(data.is_pinned);
            chat.messages = (data.messages || []).map(message => {
                if (message.role === "user" && Array.isArray(message.content)) {
                    const text = message.content.filter(item => item.type === "text")
                        .map(item => item.text || "").join("\n\n");
                    const images = message.content.filter(item => item.type === "image_url" && item.image_url?.url)
                        .map(item => item.image_url.url);
                    const pdfItem = message.content.find(item => item.type === "pdf_file");
                    return { role: "user", content: text, images, pdf: pdfItem ? { filename: pdfItem.filename, data: pdfItem.data } : null };
                }
                if (message.role === "assistant") {
                    const value = message.content;
                    if (value && typeof value === "object") {
                        return {
                            role: "assistant",
                            content: value.text || "Image result",
                            generatedImage: value.generatedImage || null,
                            imageSource: value.imageSource || null,
                            imageSourceUrl: value.imageSourceUrl || null,
                            provider: value.provider || null,
                            model: value.model || null,
                            service: value.service || null
                        };
                    }
                    return { role: "assistant", content: typeof value === "string" ? value : JSON.stringify(value) };
                }
                return { role: message.role, content: typeof message.content === "string" ? message.content : JSON.stringify(message.content) };
            });
            chat.messagesLoaded = true;
            render();
        } catch (error) {
            console.error("Load conversation:", error);
            if (requestToken === conversationLoadToken) {
                chat.messagesLoaded = false;
                alert("Unable to load this conversation. Please try again.");
            }
        } finally {
            chat.loadingMessages = false;
            if (requestToken === conversationLoadToken) renderMessages();
        }
    }

    // ==========================================
    // CHAT MANAGEMENT
    // ==========================================

    function createChat() {
        const chat = {
            id: createId(),
            serverId: null,
            title: "New Conversation",
            isPinned: false,
            messages: [],
            messagesLoaded: true,
            loadingMessages: false,
            isThinking: false,
            createdAt: Date.now()
        };

        chats.unshift(chat);
        activeChatId = chat.id;

        return chat;
    }

    function renderHistory() {
        if (!historyList) return;
        historyList.innerHTML = "";
        const orderedChats = [...chats].sort((a, b) => {
            if (Boolean(a.isPinned) !== Boolean(b.isPinned)) return a.isPinned ? -1 : 1;
            return (b.createdAt || 0) - (a.createdAt || 0);
        });
        orderedChats.forEach(chat => {
            const item = document.createElement("div");
            item.className = "history-item";
            if (chat.id === activeChatId) item.classList.add("active");
            if (chat.isPinned) item.classList.add("pinned");
            const title = document.createElement("span");
            title.className = "history-title";
            title.textContent = chat.title;
            const actions = document.createElement("div");
            actions.className = "history-actions";
            const pin = document.createElement("button");
            pin.type = "button"; pin.className = "pin-chat";
            pin.title = chat.isPinned ? "Unpin conversation" : "Pin conversation";
            pin.setAttribute("aria-label", pin.title);
            pin.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 3 6 6m-9 0 12 0-3 5v3l-3 2-3-2v-3L6 9Zm3 10-5 5"/></svg>';
            if (chat.isPinned) pin.classList.add("is-pinned");
            pin.addEventListener("click", e => { e.stopPropagation(); togglePinChat(chat.id); });
            const menuWrap = document.createElement("div"); menuWrap.className = "chat-menu-wrap";
            const menuButton = document.createElement("button"); menuButton.type = "button";
            menuButton.className = "chat-menu-trigger"; menuButton.setAttribute("aria-label", "Chat options");
            menuButton.title = "More options";
            menuButton.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/></svg>';
            const menu = document.createElement("div"); menu.className = "chat-menu hidden"; menu.setAttribute("role", "menu");
            const addOption = (label, action, extra = "") => {
                const button = document.createElement("button"); button.type = "button"; button.className = "chat-menu-option " + extra;
                button.textContent = label; button.setAttribute("role", "menuitem");
                button.addEventListener("click", e => { e.stopPropagation(); menu.classList.add("hidden"); action(); });
                menu.appendChild(button);
            };
            addOption(chat.isPinned ? "Unpin" : "Pin", () => togglePinChat(chat.id));
            addOption("Rename", () => renameChat(chat.id));
            addOption("Share", () => shareChat(chat.id));
            addOption("Delete", () => deleteChat(chat.id), "danger");
            menuButton.addEventListener("click", e => { e.stopPropagation(); document.querySelectorAll(".chat-menu").forEach(m => { if (m !== menu) m.classList.add("hidden"); }); menu.classList.toggle("hidden"); });
            menuWrap.append(menuButton, menu);
            actions.append(pin, menuWrap);
            item.append(title, actions);
            if (pendingDeleteChatId === chat.id) {
                const confirmRow = document.createElement("div"); confirmRow.className = "delete-confirm-inline";
                const prompt = document.createElement("span"); prompt.textContent = "Delete this chat?";
                const yes = document.createElement("button"); yes.type = "button"; yes.textContent = "Delete"; yes.className = "confirm-delete-button";
                yes.addEventListener("click", e => { e.stopPropagation(); performDeleteChat(chat.id); });
                const no = document.createElement("button"); no.type = "button"; no.textContent = "Cancel"; no.className = "cancel-delete-button";
                no.addEventListener("click", e => { e.stopPropagation(); pendingDeleteChatId = null; renderHistory(); });
                confirmRow.append(prompt, yes, no); item.appendChild(confirmRow);
            }
            item.addEventListener("click", async () => {
                if (pendingDeleteChatId === chat.id) return;
                pendingImages = []; pendingPDF = null; pendingImageAction = null; renderFilePreviews();
                await loadConversation(chat.id); closeSidebar();
            });
            historyList.appendChild(item);
        });
    }

    async function renameChat(id) {
        const chat = chats.find(item => item.id === id);
        if (!chat || !chat.serverId) return;
        const title = window.prompt("Rename conversation", chat.title || "");
        if (title === null) return;
        const cleaned = title.trim();
        if (cleaned.length < 1 || cleaned.length > 120) { alert("Title must be between 1 and 120 characters."); return; }
        try {
            const response = await fetch(`/api/conversations/${chat.serverId}/rename`, { method: "PATCH", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken }, body: JSON.stringify({ title: cleaned }) });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || "Unable to rename conversation.");
            chat.title = data.title; renderHistory();
        } catch (error) { alert(error.message || "Unable to rename conversation."); }
    }

    async function shareChat(id) {
        const chat = chats.find(item => item.id === id);
        if (!chat) return;
        if (!chat.serverId) {
            alert("Send at least one message and wait for it to save before sharing this chat.");
            return;
        }
        const button = document.activeElement;
        try {
            const response = await fetch(`/api/conversations/${chat.serverId}/share`, {
                method: "POST",
                credentials: "same-origin",
                headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken }
            });
            const data = await response.json();
            if (!response.ok || !data.share_url) {
                throw new Error(data.error || "Pearl AI could not create a share link.");
            }
            try {
                await navigator.clipboard.writeText(data.share_url);
                alert("Share link copied! Anyone with this link can view the shared conversation.");
            } catch (clipboardError) {
                window.prompt("Copy your Pearl AI share link:", data.share_url);
            }
        } catch (error) {
            console.error("Pearl AI share error:", error);
            alert(error.message || "Unable to create a share link. Please try again.");
        }
    }

    async function togglePinChat(id) {
        const chat = chats.find(item => item.id === id);
        if (!chat || !chat.serverId) return;

        const nextPinned = !chat.isPinned;
        try {
            const response = await fetch(
                `/api/conversations/${chat.serverId}/pin`,
                {
                    method: "PATCH",
                    credentials: "same-origin",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrfToken
                    },
                    body: JSON.stringify({ is_pinned: nextPinned })
                }
            );
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || "Unable to pin conversation.");
            chat.isPinned = Boolean(data.is_pinned);
            renderHistory();
        } catch (error) {
            console.error("Pin conversation:", error);
            alert(error.message || "Unable to update pin.");
        }
    }

    async function deleteChat(id) {
        const chat = chats.find(item => item.id === id);
        if (!chat) return;
        pendingDeleteChatId = pendingDeleteChatId === id ? null : id;
        renderHistory();
    }

    async function performDeleteChat(id) {
        const chat = chats.find(item => item.id === id);
        if (!chat) return;
        if (chat.serverId) {
            try {
                const response = await fetch(`/api/conversations/${chat.serverId}`, {
                    method: "DELETE", credentials: "same-origin",
                    headers: { "X-CSRFToken": csrfToken }
                });
                const data = await response.json().catch(() => ({}));
                if (!response.ok) throw new Error(data.error || "Delete failed.");
            } catch (error) {
                console.error("Delete conversation:", error);
                alert(error.message || "Unable to delete conversation.");
                return;
            }
        }
        chats = chats.filter(item => item.id !== id);
        pendingDeleteChatId = null;
        if (activeChatId === id) {
            activeChatId = null;
            pendingImages = []; pendingPDF = null; pendingImageAction = null;
            renderFilePreviews();
        }
        render();
    }

    function validTitle(title) {
        if (typeof title !== "string") return false;

        const cleaned = title.trim().toLowerCase();

        return cleaned.length >= 3 && ![
            "new conversation",
            "general conversation",
            "untitled conversation",
            "general chat",
            "conversation",
            "generating title..."
        ].includes(cleaned);
    }

    // ==========================================
    // MARKDOWN
    // ==========================================

    function appendInlineMarkdown(parent, text) {
        const pattern =
            /(\*\*[^*]+\*\*|__[^_]+__|~~[^~]+~~|`[^`]+`|\*[^*\n]+\*)/g;

        let lastIndex = 0;
        let match;

        while ((match = pattern.exec(text)) !== null) {
            parent.appendChild(
                document.createTextNode(
                    text.slice(lastIndex, match.index)
                )
            );

            const token = match[0];
            let element;

            if (
                token.startsWith("**") ||
                token.startsWith("__")
            ) {
                element = document.createElement("strong");
                element.textContent = token.slice(2, -2);

            } else if (token.startsWith("~~")) {
                element = document.createElement("del");
                element.textContent = token.slice(2, -2);

            } else if (token.startsWith("`")) {
                element = document.createElement("code");
                element.textContent = token.slice(1, -1);

            } else {
                element = document.createElement("em");
                element.textContent = token.slice(1, -1);
            }

            parent.appendChild(element);
            lastIndex = pattern.lastIndex;
        }

        parent.appendChild(
            document.createTextNode(text.slice(lastIndex))
        );
    }

    function renderMarkdown(container, text) {
        const lines = String(text || "").replace(/\r\n?/g, "\n").split("\n");
        let i = 0, paragraph = [], list = null, listType = null;
        const flushP = () => { if (!paragraph.length) return; const p=document.createElement("p"); appendInlineMarkdown(p, paragraph.join("\n")); container.appendChild(p); paragraph=[]; };
        const flushL = () => { if (list) container.appendChild(list); list=null; listType=null; };
        const isTable = n => n+1 < lines.length && /^\s*\|?.+\|.+\|?\s*$/.test(lines[n]) && /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(lines[n+1]);
        while (i < lines.length) {
            const line=lines[i], t=line.trim();
            if (/^```/.test(t) || /^~~~/.test(t)) {
                flushP(); flushL(); const fence=t.slice(0,3), lang=t.slice(3).trim(); const code=[]; i++;
                while(i<lines.length && !lines[i].trim().startsWith(fence)) code.push(lines[i++]);
                if(i<lines.length) i++;
                const wrap=document.createElement("div"); wrap.className="code-block";
                const head=document.createElement("div"); head.className="code-header";
                const label=document.createElement("span"); label.textContent=lang || "Code";
                const copy=document.createElement("button"); copy.type="button"; copy.className="copy-code-button"; copy.textContent="Copy";
                const pre=document.createElement("pre"), c=document.createElement("code"); c.textContent=code.join("\n"); if(lang) c.className="language-"+lang.replace(/[^a-z0-9_-]/gi, ""); pre.appendChild(c);
                copy.addEventListener("click", async()=>{try{await navigator.clipboard.writeText(c.textContent);copy.textContent="Copied";setTimeout(()=>copy.textContent="Copy",1200);}catch{copy.textContent="Select code to copy";}});
                head.append(label,copy); wrap.append(head,pre); container.appendChild(wrap); continue;
            }
            if (!t) { flushP(); flushL(); i++; continue; }
            if (isTable(i)) {
                flushP(); flushL(); const parseRow = row => row.trim().replace(/^\|/,'').replace(/\|$/,'').split('|').map(x=>x.trim());
                const headers=parseRow(lines[i]); i+=2; const table=document.createElement("table"); table.className="markdown-table";
                const thead=document.createElement("thead"), hr=document.createElement("tr"); headers.forEach(v=>{const th=document.createElement("th");appendInlineMarkdown(th,v);hr.appendChild(th);}); thead.appendChild(hr); table.appendChild(thead);
                const tbody=document.createElement("tbody"); while(i<lines.length && lines[i].includes("|") && lines[i].trim()){const tr=document.createElement("tr");parseRow(lines[i]).forEach(v=>{const td=document.createElement("td");appendInlineMarkdown(td,v);tr.appendChild(td);});tbody.appendChild(tr);i++;} table.append(tbody); container.appendChild(table); continue;
            }
            const heading=t.match(/^(#{1,6})\s+(.+)$/);
            if(heading){flushP();flushL();const h=document.createElement("h"+Math.min(6,Math.max(2,heading[1].length+1)));appendInlineMarkdown(h,heading[2]);container.appendChild(h);i++;continue;}
            if(/^\s*(---+|\*\*\*|___)\s*$/.test(t)){flushP();flushL();container.appendChild(document.createElement("hr"));i++;continue;}
            const quote=t.match(/^>\s?(.*)$/); if(quote){flushP();flushL();const b=document.createElement("blockquote");appendInlineMarkdown(b,quote[1]);container.appendChild(b);i++;continue;}
            const ul=t.match(/^[-*+]\s+(.+)$/), ol=t.match(/^\d+[.)]\s+(.+)$/);
            if(ul||ol){flushP();const typ=ul?"ul":"ol";if(!list||listType!==typ){flushL();list=document.createElement(typ);listType=typ;}const li=document.createElement("li");appendInlineMarkdown(li,(ul||ol)[1]);list.appendChild(li);i++;continue;}
            flushL();paragraph.push(t);i++;
        }
        flushP(); flushL();
    }

    function createAnswerBox(text) {
        const box = document.createElement("div");
        box.className = "answer-box";

        renderMarkdown(box, text);

        return box;
    }

    function createCodeBlock(code, language) {
        const wrapper = document.createElement("div");
        wrapper.className = "code-block";

        const header = document.createElement("div");
        header.className = "code-header";

        const label = document.createElement("span");
        label.className = "code-language";
        label.textContent = language || "Code";

        const copyButton = document.createElement("button");
        copyButton.className = "copy-code-button";
        copyButton.type = "button";
        copyButton.textContent = "Copy";

        const pre = document.createElement("pre");
        const codeElement = document.createElement("code");

        codeElement.textContent = code;

        copyButton.addEventListener("click", async () => {
            try {
                await navigator.clipboard.writeText(code);
                copyButton.textContent = "Copied!";

            } catch {
                const textArea = document.createElement("textarea");
                textArea.value = code;

                document.body.appendChild(textArea);
                textArea.select();

                const copied = document.execCommand("copy");

                textArea.remove();

                copyButton.textContent = copied
                    ? "Copied!"
                    : "Copy failed";
            }

            setTimeout(() => {
                copyButton.textContent = "Copy";
            }, 1500);
        });

        pre.appendChild(codeElement);
        header.append(label, copyButton);
        wrapper.append(header, pre);

        return wrapper;
    }

    function renderAssistantContent(container, content) {
        const pattern =
            /```([a-zA-Z0-9_+#.-]*)[ \t]*\r?\n([\s\S]*?)```/g;

        let lastIndex = 0;
        let match;

        while ((match = pattern.exec(content)) !== null) {
            const before = content
                .slice(lastIndex, match.index)
                .trim();

            if (before) {
                container.appendChild(
                    createAnswerBox(before)
                );
            }

            const language = match[1].trim();

            const code = match[2]
                .replace(/^\r?\n/, "")
                .replace(/\r?\n$/, "");

            container.appendChild(
                createCodeBlock(code, language)
            );

            lastIndex = pattern.lastIndex;
        }

        const remaining = content.slice(lastIndex).trim();

        if (remaining) {
            container.appendChild(
                createAnswerBox(remaining)
            );
        }

        if (!container.children.length && content) {
            container.appendChild(
                createAnswerBox(content)
            );
        }
    }

    // ==========================================
    // MESSAGE DISPLAY
    // ==========================================

    function renderUserContent(container, message) {
        if (message.content) {
            const text = document.createElement("div");
            text.textContent = message.content;
            container.appendChild(text);
        }

        if (message.images?.length) {
            const grid = document.createElement("div");
            grid.className = "uploaded-image-grid";

            message.images.forEach(image => {
                const img = document.createElement("img");

                img.src = image;
                img.alt = "Uploaded image";
                img.loading = "lazy";

                grid.appendChild(img);
            });

            container.appendChild(grid);
        }

        if (message.imagesUnavailable) {
            const note = document.createElement("p");

            note.textContent =
                "Previously uploaded image is unavailable.";

            note.className = "attachment-note";

            container.appendChild(note);
        }

        if (message.pdf?.filename) {
            const note = document.createElement("p");

            note.className = "attachment-note";
            note.textContent = `PDF: ${message.pdf.filename}`;

            container.appendChild(note);
        }
    }

    function addMessageToUI(role, messageData, messageIndex) {
        const message = document.createElement("div");
        message.className = role === "user" ? "message user-message" : "message assistant-message";
        const bubble = document.createElement("div");
        bubble.className = role === "user" ? "message-bubble user-bubble" : "message-bubble assistant-bubble";
        const content = document.createElement("div");
        content.className = "message-content";
        if (role === "assistant") {
            renderAssistantContent(content, messageData.content || "");
            if (messageData.generatedImage) {
                const image = document.createElement("img");
                image.src = messageData.generatedImage; image.alt = messageData.imageSource ? "Image result from the web" : "Image generated by Pearl AI";
                image.className = "generated-image"; image.loading = "lazy"; content.appendChild(image);
            }
            if (messageData.imageSource) {
                const attribution = document.createElement("div"); attribution.className = "provider-attribution";
                attribution.textContent = `Source: ${messageData.imageSource}`;
                content.appendChild(attribution);
            } else if (messageData.provider) {
                const attribution = document.createElement("div"); attribution.className = "provider-attribution";
                const providerName = String(messageData.provider).replace(/_/g, " ");
                const shortProvider = ({groq:"Groq",gemini:"Gemini",google:"Gemini",openrouter:"OpenRouter",cloudflare:"Cloudflare",photoroom:"Photoroom Sandbox","photoroom sandbox":"Photoroom Sandbox"})[providerName.toLowerCase()] || providerName;
                attribution.textContent = `Created by Pearl with ${shortProvider}`; content.appendChild(attribution);
            }
        } else { renderUserContent(content, messageData); }
        bubble.appendChild(content);

        const actions = document.createElement("div");
        actions.className = role === "user" ? "user-question-actions" : "response-actions";
        const actionIcons = {
            edit: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L8 18l-4 1 1-4Z"/></svg>',
            copy: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>',
            retry: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 7v5h-5"/><path d="M4 17v-5h5"/><path d="M5.6 9A7 7 0 0 1 18 6l2 6M4 12l2 6a7 7 0 0 0 12.4-3"/></svg>',
            download: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5M12 15V3"/></svg>',
            speak: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M11 5 6 9H3v6h3l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/></svg>'
        };
        const makeAction = (iconName, title, handler) => {
            const button = document.createElement("button"); button.type = "button";
            button.className = `response-action response-action-${iconName}`;
            button.innerHTML = actionIcons[iconName];
            button.title = title; button.setAttribute("aria-label", title);
            button.addEventListener("click", handler); return button;
        };
        if (role === "user") {
            actions.appendChild(makeAction("edit", "Edit question", () => editUserMessage(messageIndex)));
        } else {
            const speakButton = makeAction("speak", "Listen to response", () => speakText(messageData.content || "", speakButton));
            speakButton.textContent = "🔊";
            actions.appendChild(speakButton);
            actions.appendChild(makeAction("copy", "Copy response", () => copyToClipboard(messageData.content || "")));
            actions.appendChild(makeAction("retry", "Retry response", () => retryFromAssistantMessage(messageIndex)));
            if (messageData.generatedImage) actions.appendChild(makeAction("download", "Download image", () => downloadGeneratedImage(messageData.generatedImage)));
        }
        if (role === "user") { bubble.appendChild(actions); } else { bubble.appendChild(actions); }
        message.appendChild(bubble); messagesBox.appendChild(message);
    }

    async function copyToClipboard(text) {
        try { await navigator.clipboard.writeText(String(text)); }
        catch { const area=document.createElement("textarea"); area.value=String(text); document.body.appendChild(area); area.select(); document.execCommand("copy"); area.remove(); }
    }
    function extractCodeBlocks(text) {
        return [...String(text).matchAll(/```[\w+-]*\s*\n([\s\S]*?)```/g)].map(match => match[1].trim());
    }
    async function downloadGeneratedImage(dataUrl) {
        try {
            const response = await fetch(dataUrl); const blob = await response.blob();
            const url = URL.createObjectURL(blob); const link = document.createElement("a");
            link.href=url; link.download=`pearl-ai-image-${Date.now()}.png`; document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(url);
        } catch (error) { console.error("Image download failed", error); alert("Unable to download this image."); }
    }
    function retryFromUserMessage(index) {
        const chat=getActiveChat(); if (!chat || chat.isThinking) return;
        const target=chat.messages[index]; if (!target || target.role!=="user") return;
        if (target.images?.length || target.pdf) { alert("Retry for questions with attachments is not available yet."); return; }
        input.value=target.content || "";
        chat.messages=chat.messages.slice(0,index);
        render(); sendMessage({retryExisting:true});
    }
    function retryFromAssistantMessage(index) {
        const chat=getActiveChat(); if (!chat || chat.isThinking) return;
        let userIndex=index-1; while(userIndex>=0 && chat.messages[userIndex].role!=="user") userIndex--;
        if(userIndex<0) return;
        const target=chat.messages[userIndex];
        if (target.images?.length || target.pdf) { alert("Retry for questions with attachments is not available yet."); return; }
        input.value=target.content || "";
        chat.messages=chat.messages.slice(0,userIndex);
        render(); sendMessage({retryExisting:true});
    }
    function editUserMessage(index) {
        const chat=getActiveChat(); if (!chat || chat.isThinking) return;
        const target=chat.messages[index]; if (!target || target.role!=="user") return;
        if (target.images?.length || target.pdf) { alert("Editing text-only questions is supported. This question includes an attachment."); return; }
        input.value=target.content || ""; editingMessageIndex=index; input.focus(); input.style.height="auto"; input.style.height=`${Math.min(input.scrollHeight,150)}px`;
    }

    function renderMessages() {
        if (!welcome) return;

        const chat = getActiveChat();
        updateActiveChatLoadingUI();

        messagesBox.innerHTML = "";

        if (chat?.loadingMessages) {
            welcome.style.display = "none";
            messagesBox.style.display = "flex";
            const loadingRow = document.createElement("div");
            loadingRow.className = "history-loading-state";
            loadingRow.innerHTML = '<span class="small-pearl-spinner"></span><span>Loading chat…</span>';
            messagesBox.appendChild(loadingRow);
            return;
        }
        if (!chat || !chat.messages.length) {
            welcome.style.display = "flex";
            messagesBox.style.display = "none";
            return;
        }

        welcome.style.display = "none";
        messagesBox.style.display = "flex";

        chat.messages.forEach((message, index) => {
            addMessageToUI(message.role, message, index);
        });

        scrollToBottom();
    }

    function render() {
        renderHistory();
        renderMessages();
    }

    // ==========================================
    // UPLOAD MENU
    // ==========================================

    const uploadButton = document.createElement("button");

    uploadButton.type = "button";
    uploadButton.textContent = "＋";
    uploadButton.title = "Upload files";
    uploadButton.className = "upload-button";
    uploadButton.setAttribute("aria-label", "Upload files");
    uploadButton.setAttribute("aria-expanded", "false");

    composer.insertBefore(uploadButton, input);

    const uploadMenu = document.createElement("div");
    uploadMenu.className = "upload-menu";
    uploadMenu.style.display = "none";

    const imageOption = document.createElement("button");
    imageOption.type = "button";
    imageOption.textContent = "▧  Upload Image";
    imageOption.className = "upload-option";

    const pdfOption = document.createElement("button");
    pdfOption.type = "button";
    pdfOption.textContent = "▤  Upload PDF";
    pdfOption.className = "upload-option";

    uploadMenu.append(imageOption, pdfOption);

    if (getComputedStyle(composer).position === "static") {
        composer.style.position = "relative";
    }

    composer.appendChild(uploadMenu);

    const imageInput = document.createElement("input");

    imageInput.type = "file";
    imageInput.accept =
        ".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp";
    imageInput.multiple = true;
    imageInput.hidden = true;

    const pdfInput = document.createElement("input");

    pdfInput.type = "file";
    pdfInput.accept = ".pdf,application/pdf";
    pdfInput.hidden = true;

    composer.append(imageInput, pdfInput);

    function closeUploadMenu() {
        uploadMenu.style.display = "none";
        uploadButton.setAttribute("aria-expanded", "false");
    }

    uploadButton.addEventListener("click", () => {
        if (getActiveChat()?.isThinking) return;

        const open = uploadMenu.style.display === "block";

        uploadMenu.style.display = open ? "none" : "block";

        uploadButton.setAttribute(
            "aria-expanded",
            String(!open)
        );
    });

    imageOption.addEventListener("click", () => {
        closeUploadMenu();

        if (!getActiveChat()?.isThinking) {
            imageInput.click();
        }
    });

    pdfOption.addEventListener("click", () => {
        closeUploadMenu();

        if (!getActiveChat()?.isThinking) {
            pdfInput.click();
        }
    });

    // Add clipboard images to the same pending-image queue used by file uploads.
    async function addClipboardImages(files) {
        const imageFiles = Array.from(files || []).filter(file =>
            file && ALLOWED_TYPES.includes(file.type)
        );

        if (!imageFiles.length) return false;

        if (pendingImages.length + imageFiles.length > MAX_IMAGES) {
            alert("Maximum 3 images allowed.");
            return true;
        }

        for (const file of imageFiles) {
            if (file.size > MAX_IMAGE_SIZE) {
                alert("Each image must be smaller than 5 MB.");
                continue;
            }
            if (!file.size) {
                alert("The copied image is empty.");
                continue;
            }
            try {
                pendingImages.push(await readFileAsDataURL(file));
            } catch (error) {
                console.error("Clipboard image read error:", error);
                alert("Unable to paste this image. Please try Upload Image.");
            }
        }

        renderFilePreviews();
        return true;
    }

    // Desktop: Ctrl+V / Cmd+V while the message box is focused.
    input.addEventListener("paste", async event => {
        const items = Array.from(event.clipboardData?.items || []);
        const imageFiles = items
            .filter(item => item.kind === "file" && item.type.startsWith("image/"))
            .map(item => item.getAsFile())
            .filter(Boolean);

        if (!imageFiles.length) return; // Keep normal text paste unchanged.
        event.preventDefault();
        if (getActiveChat()?.isThinking) return;
        await addClipboardImages(imageFiles);
    });

    // Desktop and mobile: paste directly into the message box.
    // Ctrl+V / Cmd+V, right-click > Paste, and the phone's long-press > Paste
    // all use this native textarea paste event when the browser exposes image data.
    // No custom Paste button is added to the + upload menu.

    document.addEventListener("click", event => {
        if (
            !uploadMenu.contains(event.target) &&
            !uploadButton.contains(event.target)
        ) {
            closeUploadMenu();
        }
    });

    // ==========================================
    // FILE PREVIEWS
    // ==========================================

    const previewContainer = document.createElement("div");

    previewContainer.className = "file-preview-container";

    // Keep attachment previews directly ABOVE the composer on desktop and mobile.
    composer.insertAdjacentElement(
        "beforebegin",
        previewContainer
    );

    function createRemoveButton(callback) {
        const button = document.createElement("button");

        button.type = "button";
        button.textContent = "×";
        button.title = "Remove attachment";
        button.className = "remove-file-button";

        button.addEventListener("click", callback);

        return button;
    }

    function renderFilePreviews() {
        previewContainer.innerHTML = "";

        previewContainer.style.display =
            pendingImages.length || pendingPDF
                ? "flex"
                : "none";

        pendingImages.forEach((image, index) => {
            const wrapper = document.createElement("div");

            wrapper.className = "image-preview-item";

            const img = document.createElement("img");

            img.src = image;
            img.alt = "Image preview";

            const remove = createRemoveButton(() => {
                pendingImages.splice(index, 1);
                renderFilePreviews();
            });

            wrapper.append(img, remove);

            previewContainer.appendChild(wrapper);
        });

        if (pendingPDF) {
            const wrapper = document.createElement("div");

            wrapper.className = "pdf-preview-item";

            const icon = document.createElement("strong");
            icon.textContent = "PDF";

            const name = document.createElement("span");

            name.textContent = pendingPDF.filename;
            name.title = pendingPDF.filename;

            const remove = createRemoveButton(() => {
                pendingPDF = null;
                renderFilePreviews();
            });

            wrapper.append(icon, name, remove);

            previewContainer.appendChild(wrapper);
        }
    }

    // ==========================================
    // IMAGE UPLOAD
    // ==========================================

    imageInput.addEventListener("change", async () => {
        const files = Array.from(imageInput.files || []);

        if (pendingImages.length + files.length > MAX_IMAGES) {
            alert("Maximum 3 images allowed.");
            imageInput.value = "";
            return;
        }

        for (const file of files) {
            const validExtension =
                /\.(jpe?g|png|webp)$/i.test(file.name);

            const validType =
                ALLOWED_TYPES.includes(file.type);

            if (!validExtension || !validType) {
                alert(
                    "Only valid JPG, JPEG, PNG and WEBP images are supported."
                );
                continue;
            }

            if (file.size > MAX_IMAGE_SIZE) {
                alert("Each image must be smaller than 5 MB.");
                continue;
            }

            if (!file.size) {
                alert("The selected image is empty.");
                continue;
            }

            try {
                const dataUrl = await readFileAsDataURL(file);

                pendingImages.push(dataUrl);

            } catch (error) {
                alert(error.message);
            }
        }

        renderFilePreviews();
        imageInput.value = "";
    });

    // ==========================================
    // PDF UPLOAD
    // ==========================================

    pdfInput.addEventListener("change", async () => {
        const file = pdfInput.files?.[0];

        if (!file) return;

        if (!file.name.toLowerCase().endsWith(".pdf")) {
            alert("Please select a PDF file.");
            pdfInput.value = "";
            return;
        }

        if (file.size > MAX_PDF_SIZE) {
            alert("PDF size must be smaller than 8 MB.");
            pdfInput.value = "";
            return;
        }

        if (!file.size) {
            alert("The selected PDF is empty.");
            pdfInput.value = "";
            return;
        }

        try {
            const buffer = await file.arrayBuffer();
            const bytes = new Uint8Array(buffer);

            const header = new TextDecoder("latin1").decode(
                bytes.subarray(0, 1024)
            );

            if (!header.includes("%PDF-")) {
                throw new Error(
                    "This file is not a genuine PDF. Download or export the original document as PDF first."
                );
            }

            let binary = "";
            const chunkSize = 0x8000;

            for (
                let i = 0;
                i < bytes.length;
                i += chunkSize
            ) {
                const chunk = bytes.subarray(
                    i,
                    Math.min(i + chunkSize, bytes.length)
                );

                binary += String.fromCharCode(...chunk);
            }

            const base64 = btoa(binary);

            pendingPDF = {
                filename: file.name,
                data: "data:application/pdf;base64," + base64
            };

            renderFilePreviews();

        } catch (error) {
            console.error("PDF upload error:", error);
            alert("PDF Error: " + error.message);

        } finally {
            pdfInput.value = "";
        }
    });

    // ==========================================
    // REQUEST FORMAT
    // ==========================================

    function createRequestMessages(messages) {
        // Local failure bubbles are UI-only; never feed them back to the model.
        return messages.filter(message => !message.isTransientError).map(message => {
            if (message.role === "assistant") {
                return {
                    role: "assistant",
                    content: message.content
                };
            }

            const attachments = [];

            if (message.content) {
                attachments.push({
                    type: "text",
                    text: message.content
                });
            }

            (message.images || []).forEach(image => {
                attachments.push({
                    type: "image_url",
                    image_url: {
                        url: image
                    }
                });
            });

            if (message.pdf) {
                attachments.push({
                    type: "pdf_file",
                    filename: message.pdf.filename,
                    data: message.pdf.data
                });
            }

            if (attachments.length) {
                return {
                    role: "user",
                    content: attachments
                };
            }

            return {
                role: "user",
                content: message.content || ""
            };
        });
    }

    // ==========================================
    // SEND MESSAGE
    // ==========================================

    async function sendMessage(options = {}) {
        const text = input.value.trim();

        if (!text && !pendingImages.length && !pendingPDF) {
            return;
        }
        if (!text && pendingImageAction === "describe_change") {
            alert("Describe how you want to edit the image.");
            return;
        }

        let chat = getActiveChat();

        if (!chat) {
            chat = createChat();
        }

        const localChatId = chat.id;
        if (chat.isThinking) return;
        const editIndex = editingMessageIndex;
        const isEditing = Number.isInteger(editIndex);
        const isFirstMessage = chat.messages.length === 0 || (isEditing && editIndex === 0);

        const uploadedImages = [...pendingImages];
        const requestedImageAction = pendingImageAction;

        const uploadedPDF = pendingPDF
            ? {
                filename: pendingPDF.filename,
                data: pendingPDF.data
            }
            : null;

        // Resolve the originating chat before editing or appending messages.
        // Keep this declaration above every use to avoid a const temporal-dead-zone error.
        const currentChat = chats.find(item => item.id === localChatId);
        if (!currentChat) return;

        if (isEditing) {
            currentChat.messages = currentChat.messages.slice(0, editIndex);
            editingMessageIndex = null;
        }

        // Optimistically append the user's message before ANY network request.
        // This makes Enter and the send arrow feel instant, even if intent detection is slow.

        currentChat.messages.push({
            role: "user",
            content: text,
            images: uploadedImages,
            pdf: uploadedPDF
        });

        input.value = "";
        input.style.height = "auto";
        pendingImages = [];
        pendingPDF = null;
        pendingImageAction = null;
        renderFilePreviews();

        if (isFirstMessage && welcome) {
            welcome.style.display = "none";
            messagesBox.style.display = "flex";
        }
        render(); // paint user message immediately
        setLoading(true, currentChat);

        let imageTaskForFallback = null;
        let isPhotoroomRequestForFallback = false;
        try {
            const imageTask = await detectImageTask(
                text,
                uploadedImages.length > 0
            );

            const promptRequestsBackgroundRemoval =
                /(?:remove|erase|delete|clear|transparent|cut\s*out).{0,30}background|background.{0,30}(?:remove|erase|delete|transparent)/i.test(text);
            const phootoroomOperation = requestedImageAction ||
                (promptRequestsBackgroundRemoval ? "remove_background" :
                    (imageTask.isImageEditing ? "describe_change" : null));
            const isPhotoroomRequest = uploadedImages.length > 0 && Boolean(phootoroomOperation);
            imageTaskForFallback = imageTask;
            isPhotoroomRequestForFallback = isPhotoroomRequest;
            const isImageRequest =
                imageTask.isImageGeneration ||
                imageTask.isImageEditing ||
                isPhotoroomRequest;

            if (isImageRequest && !imageTask.imagePrompt &&
                !(isPhotoroomRequest && phootoroomOperation === "remove_background")) {
                alert("Describe the image you want to create or edit.");
                return;
            }

            const requestMessages = createRequestMessages(
                currentChat.messages
            );

            const requestBody = isPhotoroomRequest
                ? {
                    prompt: text,
                    user_message: text || "Remove image background",
                    operation: phootoroomOperation,
                    image: uploadedImages[0],
                    conversation_id: currentChat.serverId || null
                }
                : imageTask.isImageGeneration
                    ? {
                        prompt: imageTask.imagePrompt,
                        user_message: text,
                        conversation_id: currentChat.serverId || null
                    }
                    : {
                        messages: requestMessages,
                        conversation_id: currentChat.serverId || null,
                        ...(options.retryExisting ? { retry: true } : {}),
                        ...(isEditing ? { retry: true, replace_from_index: editIndex } : {})
                    };

            const requestUrl = isPhotoroomRequest
                ? "/edit-image"
                : imageTask.isImageGeneration
                    ? "/generate-image"
                    : "/chat";

            const response = await fetch(
                requestUrl,
                {
                    method: "POST",

                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrfToken
                    },

                    credentials: "same-origin",

                    body: JSON.stringify(requestBody)
                }
            );

            if (response.status === 401 || response.redirected) {
                location.href = "/login";
                return;
            }

            const responseText = await response.text();

            let data;

            try {
                data = JSON.parse(responseText);
            } catch {
                console.error(
                    "Invalid server response:",
                    responseText
                );

                throw new Error(
                    `Server returned invalid response (${response.status}).`
                );
            }

            if (!response.ok) {
                throw new Error(
                    data.reply ||
                    data.error ||
                    `Server error: ${response.status}`
                );
            }

            if (isImageRequest) {
                if (
                    typeof data.image !== "string" ||
                    !data.image.startsWith("data:image/")
                ) {
                    throw new Error(
                        "Pearl AI did not receive a valid image."
                    );
                }

            } else if (
                typeof data.reply !== "string" ||
                !data.reply.trim()
            ) {
                throw new Error("Invalid response from Pearl AI.");
            }

            const existingChat = chats.find(item => item === currentChat);

            // The user may have deleted this chat while its request was running.
            if (!existingChat) return;

            if (data.conversation_id) {
                const oldId = existingChat.id;
                existingChat.serverId = Number(data.conversation_id);
                existingChat.id = String(data.conversation_id);
                if (activeChatId === oldId) {
                    activeChatId = existingChat.id;
                }
                if (oldId !== existingChat.id) {
                    chats = chats.map(item => item === existingChat ? existingChat : item);
                }
            }

            if (isFirstMessage) {
                if (!validTitle(data.title)) {
                    throw new Error("Pearl AI did not generate a valid conversation title. Please retry.");
                }
                existingChat.title = data.title.trim().slice(0, 60);
            } else if (validTitle(data.title)) {
                existingChat.title = data.title.trim().slice(0, 60);
            }

            existingChat.messages.push({
                role: "assistant",

                content: isImageRequest
                    ? (
                        isPhotoroomRequest
                            ? (phootoroomOperation === "remove_background"
                                ? "Here is your image with the background removed."
                                : "Here is your edited image.")
                            : "Here is your generated image."
                    )
                    : data.reply.trim(),

                ...(isImageRequest
                    ? { generatedImage: data.image }
                    : {}),
                provider: data.provider || null,
                model: data.model || null,
                service: data.service || null
            });

        } catch (error) {
            console.error("Pearl AI error:", error);

            const existingChat = chats.find(item => item === currentChat);
            let fallbackSucceeded = false;

            // Only image-generation failures use web-image fallback. Image editing
            // and ordinary chat errors retain their existing behavior.
            if (existingChat && imageTaskForFallback?.isImageGeneration && !isPhotoroomRequestForFallback) {
                try {
                    const fallbackResponse = await fetch("/image-search-fallback", {
                        method: "POST",
                        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
                        credentials: "same-origin",
                        body: JSON.stringify({
                            prompt: imageTaskForFallback.imagePrompt,
                            user_message: text || imageTaskForFallback.imagePrompt,
                            conversation_id: existingChat.serverId || null
                        })
                    });
                    const fallbackData = await fallbackResponse.json();
                    if (!fallbackResponse.ok || typeof fallbackData.image !== "string" || !fallbackData.image.startsWith("/image-proxy?url=")) {
                        throw new Error(fallbackData.error || "No fallback image was found.");
                    }
                    if (fallbackData.conversation_id) {
                        const oldId = existingChat.id;
                        existingChat.serverId = Number(fallbackData.conversation_id);
                        existingChat.id = String(fallbackData.conversation_id);
                        if (activeChatId === oldId) activeChatId = existingChat.id;
                    }
                    if (validTitle(fallbackData.title)) existingChat.title = fallbackData.title.trim().slice(0, 60);
                    existingChat.messages.push({
                        role: "assistant",
                        content: "Here is an image result.",
                        generatedImage: fallbackData.image,
                        imageSource: fallbackData.image_source || "Openverse",
                        imageSourceUrl: fallbackData.image_source_url || null,
                        provider: null, model: null, service: "image_search_fallback"
                    });
                    fallbackSucceeded = true;
                } catch (fallbackError) {
                    console.warn("Pearl AI image-search fallback failed:", fallbackError);
                }
            }

            if (existingChat && !fallbackSucceeded) {
                // Do not remove the user's already displayed message on failure.
                existingChat.messages.push({
                    role: "assistant",
                    content: `I couldn't complete that request: ${error.message || "Unable to connect to Pearl AI."}`,
                    isTransientError: true,
                    provider: null,
                    model: null,
                    service: null
                });
            }

        } finally {
            setLoading(false, currentChat);
            render();
            if (getActiveChat() === currentChat) input.focus();
        }
    }

    // ==========================================
    // LOADING
    // ==========================================

    function updateActiveChatLoadingUI() {
        const activeChat = getActiveChat();
        const activeIsThinking = Boolean(activeChat?.isThinking);

        // Lock only the composer for the chat currently on screen.
        // Sidebar/history controls remain interactive at all times.
        sendButton.disabled = activeIsThinking;
        input.disabled = activeIsThinking;
        uploadButton.disabled = activeIsThinking;
        imageOption.disabled = activeIsThinking;
        pdfOption.disabled = activeIsThinking;

        if (typing) {
            typing.style.display = activeIsThinking ? "flex" : "none";
        }
    }

    function setLoading(state, chat) {
        if (!chat) return;
        chat.isThinking = Boolean(state);
        updateActiveChatLoadingUI();
        renderHistory();
    }

    sendButton.addEventListener("click", sendMessage);

    input.addEventListener("keydown", event => {
        if (
            event.key === "Enter" &&
            !event.shiftKey
        ) {
            event.preventDefault();
            sendMessage();
        }
    });

    input.addEventListener("input", () => {
        input.style.height = "auto";

        input.style.height =
            Math.min(input.scrollHeight, 150) + "px";
    });

    // ==========================================
    // NEW CHAT
    // ==========================================

    newChatButton?.addEventListener("click", () => {
        conversationLoadToken++;
        activeChatId = null;
        pendingDeleteChatId = null;

        pendingImages = [];
        pendingPDF = null;
        pendingImageAction = null;

        input.value = "";
        input.style.height = "auto";

        renderFilePreviews();
        render();

        closeSidebar();
        input.focus();
    });

    // ==========================================
    // SETTINGS AND ABOUT
    // ==========================================

    const settingsButton = $("settingsButton");
    const settingsModal = $("settingsModal");
    const closeSettings = $("closeSettings");

    // Profile popup and browser-persistent profile photo shared by every avatar.
    const profileCardButton = $("profileCardButton");
    const profilePopup = $("profilePopup");
    const profilePhotoInput = $("profilePhotoInput");
    const removeProfilePhotoButton = $("removeProfilePhoto");

    function applySavedProfilePhoto(dataUrl) {
        document.querySelectorAll("[data-profile-avatar]").forEach(avatar => {
            // Remove every previous image node and background before applying the one current image.
            avatar.querySelectorAll("img").forEach(image => {
                image.removeAttribute("src");
                image.removeAttribute("srcset");
                image.remove();
            });
            avatar.style.removeProperty("background-image");
            let fallback = avatar.querySelector(".profile-avatar-fallback");
            if (!fallback) {
                fallback = document.createElement("span");
                fallback.className = "profile-avatar-fallback";
                fallback.textContent = (document.body.dataset.pearlId || "PE").split("-")[1]?.slice(0, 2).toUpperCase() || "PE";
                avatar.appendChild(fallback);
            }
            if (dataUrl) {
                const image = document.createElement("img");
                image.className = "profile-photo-image";
                image.alt = "Profile photo";
                image.decoding = "async";
                image.src = dataUrl;
                avatar.insertBefore(image, fallback);
                fallback.hidden = true;
            } else {
                fallback.hidden = false;
            }
        });
    }

    // The server account is the source of truth; local browser storage is not
    // used for profile photos, so the same photo appears on every signed-in device.
    applySavedProfilePhoto(null);

    profileCardButton?.addEventListener("click", event => {
        event.stopPropagation();
        const willOpen = profilePopup?.classList.contains("hidden");
        profilePopup?.classList.toggle("hidden", !willOpen);
        profileCardButton.setAttribute("aria-expanded", String(Boolean(willOpen)));
    });
    document.addEventListener("click", event => {
        if (profilePopup && !profilePopup.classList.contains("hidden") && !profilePopup.contains(event.target) && !profileCardButton?.contains(event.target)) {
            profilePopup.classList.add("hidden");
            profileCardButton?.setAttribute("aria-expanded", "false");
        }
    });

    $("changeProfilePhoto")?.addEventListener("click", () => profilePhotoInput?.click());

    profilePhotoInput?.addEventListener("change", () => {
        const file = profilePhotoInput.files?.[0];
        if (!file) return;
        const allowedTypes = ["image/jpeg", "image/png", "image/webp"];
        if (!allowedTypes.includes(file.type) || file.size > 2 * 1024 * 1024) {
            alert("Choose a PNG, JPG or WEBP image smaller than 2 MB.");
            profilePhotoInput.value = "";
            return;
        }
        const reader = new FileReader();
        reader.onload = () => {
            if (typeof reader.result !== "string") return;
            fetch("/api/account/profile-photo", {
                method: "PUT",
                credentials: "same-origin",
                headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
                body: JSON.stringify({ image: reader.result })
            }).then(async response => {
                const result = await response.json();
                if (!response.ok) throw new Error(result.error || "Unable to save profile photo.");
                applySavedProfilePhoto(result.profile_photo);
                const feedback = $("profileFeedback");
                if (feedback) feedback.textContent = "Profile photo saved to your PEARL AI account. It will appear on your other devices.";
            }).catch(error => {
                const feedback = $("profileFeedback");
                if (feedback) feedback.textContent = error.message || "Unable to save profile photo.";
                else alert(error.message || "Unable to save profile photo.");
            }).finally(() => { profilePhotoInput.value = ""; });
        };
        reader.onerror = () => alert("Unable to read the selected image.");
        reader.readAsDataURL(file);
    });

    removeProfilePhotoButton?.addEventListener("click", async () => {
        try {
            const response = await fetch("/api/account/profile-photo", {
                method: "DELETE",
                credentials: "same-origin",
                headers: { "X-CSRFToken": csrfToken }
            });
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || "Unable to remove profile photo.");
            applySavedProfilePhoto(null);
            if (profilePhotoInput) profilePhotoInput.value = "";
            const feedback = $("profileFeedback");
            if (feedback) feedback.textContent = "Profile photo removed from your account on all devices.";
        } catch (error) {
            const feedback = $("profileFeedback");
            if (feedback) feedback.textContent = error.message || "Unable to remove profile photo.";
        }
    });


    // Appearance preferences are stored locally and applied to the whole app.
    const appearanceKeys = {
        theme: "pearl-theme",
        accent: "pearl-accent-color",
        chatBg: "pearl-chat-background",
        fontSize: "pearl-font-size",
        fontStyle: "pearl-font-style",
        animations: "pearl-smooth-animations"
    };
    const root = document.documentElement;

    function saveSyncedAppearance() {
        const preferences = {
            theme: localStorage.getItem(appearanceKeys.theme) || "dark",
            accent: localStorage.getItem(appearanceKeys.accent) || "#06b6d4",
            chatBg: localStorage.getItem(appearanceKeys.chatBg) || "#202638",
            fontSize: localStorage.getItem(appearanceKeys.fontSize) || "large",
            fontStyle: localStorage.getItem(appearanceKeys.fontStyle) || "hunter",
            animations: localStorage.getItem(appearanceKeys.animations) || "on"
        };
        fetch("/api/account/preferences", {
            method: "PUT",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
            body: JSON.stringify(preferences)
        }).then(response => {
            if (!response.ok) return response.json().then(data => { throw new Error(data.error || "Preference sync failed."); });
        }).catch(error => console.warn("PEARL AI preference sync failed:", error));
    }

    async function loadSyncedAccountData() {
        try {
            const response = await fetch("/api/account/me", { credentials: "same-origin", cache: "no-store" });
            if (!response.ok) return;
            const data = await response.json();
            if (data.profile_photo) applySavedProfilePhoto(data.profile_photo);
            const preferences = data.preferences || {};
            if (!Object.keys(preferences).length) {
                // Migrate this account's existing browser appearance choices once.
                saveSyncedAppearance();
                return;
            }
            if (preferences.theme) applyTheme(preferences.theme, false);
            if (preferences.accent) applyAccent(preferences.accent, false);
            if (preferences.chatBg) applyChatBackground(preferences.chatBg, false);
            if (preferences.fontSize) applyFontSize(preferences.fontSize, false);
            if (preferences.fontStyle) applyFontStyle(preferences.fontStyle, false);
            if (preferences.animations) applyAnimations(preferences.animations === "on", false);
        } catch (error) {
            console.warn("PEARL AI account sync could not load:", error);
        }
    }
    function applyTheme(theme, persist = true) {
        const selected = ["light", "dark"].includes(theme) ? theme : "dark";
        root.dataset.theme = selected;
        document.querySelectorAll("[data-theme-choice]").forEach(button => {
            const active = button.dataset.themeChoice === selected;
            button.classList.toggle("active", active);
            button.setAttribute("aria-pressed", String(active));
        });
        if (persist) localStorage.setItem(appearanceKeys.theme, selected);
        if (persist) saveSyncedAppearance();
    }
    function applyAccent(color, persist = true) {
        const allowed = ["#8b5cf6", "#3b82f6", "#06b6d4"];
        const value = allowed.includes((color || "").toLowerCase()) ? color.toLowerCase() : "#06b6d4";
        root.style.setProperty("--primary", value);
        root.style.setProperty("--primary-hover", value);
        root.style.setProperty("--purple", value);
        document.querySelectorAll("[data-accent]").forEach(button => {
            const active = button.dataset.accent.toLowerCase() === value;
            button.classList.toggle("active", active);
            button.setAttribute("aria-pressed", String(active));
        });
        if (persist) localStorage.setItem(appearanceKeys.accent, value);
        if (persist) saveSyncedAppearance();
    }
    function applyChatBackground(color, persist = true) {
        const allowed = ["#17212d", "#202638"];
        const value = allowed.includes((color || "").toLowerCase()) ? color.toLowerCase() : "#202638";
        root.style.setProperty("--chat-background", value);
        const preview = $("chatLivePreview");
        if (preview) preview.style.background = value;
        document.querySelectorAll("[data-chat-bg]").forEach(button => {
            const active = button.dataset.chatBg.toLowerCase() === value;
            button.classList.toggle("active", active);
            button.setAttribute("aria-pressed", String(active));
        });
        if (persist) localStorage.setItem(appearanceKeys.chatBg, value);
        if (persist) saveSyncedAppearance();
    }
    function applyFontSize(size, persist = true) {
        const value = ["medium", "large"].includes(size) ? size : "large";
        root.dataset.fontSize = value;
        document.querySelectorAll("[data-font-size]").forEach(button => {
            const active = button.dataset.fontSize === value;
            button.classList.toggle("active", active);
            button.setAttribute("aria-pressed", String(active));
        });
        if (persist) localStorage.setItem(appearanceKeys.fontSize, value);
        if (persist) saveSyncedAppearance();
    }
    function applyFontStyle(style, persist = true) {
        const value = ["hunter", "grayson"].includes(style) ? style : "hunter";
        const stacks = {
            hunter: 'Georgia, "Times New Roman", serif',
            grayson: '"Trebuchet MS", "Segoe UI", sans-serif',
        };
        root.style.setProperty("--app-font-family", stacks[value]);
        root.dataset.fontStyle = value;
        document.querySelectorAll("[data-font-style]").forEach(button => {
            const active = button.dataset.fontStyle === value;
            button.classList.toggle("active", active);
            button.setAttribute("aria-pressed", String(active));
        });
        if (persist) localStorage.setItem(appearanceKeys.fontStyle, value);
        if (persist) saveSyncedAppearance();
    }
    function applyAnimations(enabled, persist = true) {
        const on = Boolean(enabled);
        root.classList.toggle("no-animations", !on);
        const toggle = $("smoothAnimationsToggle");
        if (toggle) toggle.checked = on;
        if (persist) localStorage.setItem(appearanceKeys.animations, on ? "on" : "off");
        if (persist) saveSyncedAppearance();
    }
    applyTheme(localStorage.getItem(appearanceKeys.theme) || "dark");
    applyAccent(localStorage.getItem(appearanceKeys.accent) || "#06b6d4");
    applyChatBackground(localStorage.getItem(appearanceKeys.chatBg) || "#202638");
    applyFontSize(localStorage.getItem(appearanceKeys.fontSize) || "large");
    applyFontStyle(localStorage.getItem(appearanceKeys.fontStyle) || "hunter");
    applyAnimations(localStorage.getItem(appearanceKeys.animations) !== "off");
    loadSyncedAccountData();
    document.querySelectorAll("[data-theme-choice]").forEach(button => button.addEventListener("click", () => applyTheme(button.dataset.themeChoice)));
    document.querySelectorAll("[data-accent]").forEach(button => button.addEventListener("click", () => applyAccent(button.dataset.accent)));
    document.querySelectorAll("[data-chat-bg]").forEach(button => button.addEventListener("click", () => applyChatBackground(button.dataset.chatBg)));
    document.querySelectorAll("[data-font-size]").forEach(button => button.addEventListener("click", () => applyFontSize(button.dataset.fontSize)));
    document.querySelectorAll("[data-font-style]").forEach(button => button.addEventListener("click", () => applyFontStyle(button.dataset.fontStyle)));
    $("smoothAnimationsToggle")?.addEventListener("change", event => applyAnimations(event.target.checked));

    async function settingsRequest(url, method, body) {
        const response = await fetch(url, {
            method,
            credentials: "same-origin",
            headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
            body: JSON.stringify(body || {})
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || "Unable to save settings.");
        return data;
    }

    const settingsNav = document.querySelector(".settings-nav");
    const settingsPanels = [...document.querySelectorAll(".settings-detail")];
    function showSettingsPanel(panelId) {
        settingsNav?.classList.add("hidden");
        settingsPanels.forEach(panel => panel.classList.toggle("hidden", panel.id !== panelId));
    }
    function showSettingsHome() {
        settingsPanels.forEach(panel => panel.classList.add("hidden"));
        settingsNav?.classList.remove("hidden");
    }
    document.querySelectorAll("[data-settings-panel]").forEach(row => row.addEventListener("click", () => showSettingsPanel(row.dataset.settingsPanel)));
    document.querySelectorAll("[data-settings-back]").forEach(button => button.addEventListener("click", showSettingsHome));
    document.querySelectorAll(".password-toggle").forEach(button => button.addEventListener("click", () => {
        const field = $(button.dataset.passwordTarget);
        if (!field) return;
        const reveal = field.type === "password";
        field.type = reveal ? "text" : "password";
        button.innerHTML = reveal ? '<span aria-hidden="true">⊘</span>' : '<span aria-hidden="true">◉</span>';
        button.setAttribute("aria-label", reveal ? "Hide password" : "Show password");
    }));


    $("changePasswordButton")?.addEventListener("click", async () => {
        const feedback = $("passwordFeedback");
        const button = $("changePasswordButton");
        button.disabled = true;
        try {
            await settingsRequest("/api/settings/password", "POST", {
                current_password: $("currentPassword").value,
                new_password: $("newPassword").value,
                confirm_password: $("confirmNewPassword").value
            });
            feedback.textContent = "Password changed successfully.";
            ["currentPassword", "newPassword", "confirmNewPassword"].forEach(id => $(id).value = "");
        } catch (error) { feedback.textContent = error.message; }
        finally { button.disabled = false; }
    });

    // Confirmation dialog for irreversible Danger Zone actions.
    const settingsConfirmModal = $("settingsConfirmModal");
    const confirmTitle = $("settingsConfirmTitle");
    const confirmMessage = $("settingsConfirmMessage");
    const confirmAccept = $("acceptSettingsConfirm");
    const confirmCancel = $("cancelSettingsConfirm");
    const deleteAccountPasswordWrap = $("deleteAccountPasswordWrap");
    let pendingDangerAction = null;
    function openDangerConfirmation(kind) {
        pendingDangerAction = kind;
        const deletingAccount = kind === "account";
        confirmTitle.textContent = deletingAccount ? "Delete PEARL AI Account?" : "Clear All Chats?";
        confirmMessage.textContent = deletingAccount
            ? "This permanently deletes your account, conversations and associated data. This action cannot be undone."
            : "This permanently deletes every conversation in your chat history. This action cannot be undone.";
        deleteAccountPasswordWrap?.classList.toggle("hidden", !deletingAccount);
        $("deleteAccountPassword").value = "";
        $("deleteAccountWord").value = "";
        $("confirmFeedback").textContent = "";
        confirmAccept.textContent = deletingAccount ? "Confirm Delete" : "Clear All Chats";
        settingsConfirmModal?.classList.remove("hidden");
    }
    function closeDangerConfirmation() {
        settingsConfirmModal?.classList.add("hidden");
        pendingDangerAction = null;
    }
    confirmCancel?.addEventListener("click", closeDangerConfirmation);
    settingsConfirmModal?.addEventListener("click", event => {
        if (event.target === settingsConfirmModal) closeDangerConfirmation();
    });
    $("deleteAllChatsButton")?.addEventListener("click", () => openDangerConfirmation("chats"));
    $("deleteAccountButton")?.addEventListener("click", () => openDangerConfirmation("account"));
    confirmAccept?.addEventListener("click", async () => {
        const kind = pendingDangerAction;
        if (!kind) return;
        const button = confirmAccept;
        const feedback = $("confirmFeedback");
        button.disabled = true;
        try {
            if (kind === "chats") {
                const data = await settingsRequest("/api/conversations", "DELETE", {});
                chats = [];
                activeChatId = null;
                pendingImages = [];
                pendingPDF = null;
                pendingImageAction = null;
                renderFilePreviews();
                render();
                renderHistory();
                closeDangerConfirmation();
                $("deleteFeedback").textContent = `${data.deleted} chats deleted successfully.`;
            } else {
                const data = await settingsRequest("/api/settings/delete-account", "POST", {
                    current_password: $("deleteAccountPassword").value,
                    confirmation: $("deleteAccountWord").value
                });
                window.location.assign(data.redirect || "/login");
            }
        } catch (error) {
            feedback.textContent = error.message;
        } finally {
            button.disabled = false;
        }
    });
    $("viewChatHistoryButton")?.addEventListener("click", () => {
        closeSettingsModal();
        openSidebar();
    });

    // Password strength meter and live requirements checklist.
    function updatePasswordStrength() {
        const value = $("newPassword")?.value || "";
        const rules = {
            length: value.length >= 8,
            upper: /[A-Z]/.test(value),
            lower: /[a-z]/.test(value),
            number: /[0-9]/.test(value),
            symbol: /[^A-Za-z0-9]/.test(value)
        };
        Object.entries(rules).forEach(([rule, passed]) => {
            const item = document.querySelector(`[data-rule="${rule}"]`);
            item?.classList.toggle("passed", passed);
        });
        const score = Object.values(rules).filter(Boolean).length;
        const bar = $("passwordStrengthBar");
        if (bar) bar.style.width = `${score * 20}%`;
        const strength = $("passwordStrengthText");
        if (strength) strength.textContent = !value ? "Password strength: Not entered" : `Password strength: ${["Very weak", "Weak", "Fair", "Good", "Strong", "Very strong"][score]}`;
    }
    $("newPassword")?.addEventListener("input", updatePasswordStrength);

    $("copyPearlId")?.addEventListener("click", async () => {
        const value = $("settingsPearlId")?.textContent?.trim();
        if (!value) return;
        try { await navigator.clipboard.writeText(value); $("copyPearlId").textContent = "Copied"; }
        catch { alert("Unable to copy Pearl ID. Please select and copy it manually."); }
    });

    function openSettingsModal() {
        profilePopup?.classList.add("hidden");
        profileCardButton?.setAttribute("aria-expanded", "false");
        showSettingsHome();
        settingsModal?.classList.remove("hidden");
        settingsModal?.classList.add("active");
        closeSidebar();
    }

    function closeSettingsModal() {
        settingsModal?.classList.remove("active");
        settingsModal?.classList.add("hidden");
    }

    settingsButton?.addEventListener("click", openSettingsModal);
    closeSettings?.addEventListener("click", closeSettingsModal);

    settingsModal?.addEventListener("click", event => {
        if (event.target === settingsModal) {
            closeSettingsModal();
        }
    });

    document.querySelectorAll(".quick-action[data-prompt]").forEach(button => {
        button.addEventListener("click", () => {
            const prefix = button.dataset.prompt || "";

            input.value = prefix;
            input.focus();

            input.setSelectionRange(
                prefix.length,
                prefix.length
            );

            input.dispatchEvent(
                new Event("input", { bubbles: true })
            );
        });
    });

    aboutButton?.addEventListener("click", () => {
        closeSettingsModal();

        aboutModal?.classList.remove("hidden");
        aboutModal?.classList.add("active");
    });

    function closeAboutModal() {
        aboutModal?.classList.remove("active");
        aboutModal?.classList.add("hidden");
    }

    closeAbout?.addEventListener(
        "click",
        closeAboutModal
    );

    aboutModal?.addEventListener("click", event => {
        if (event.target === aboutModal) {
            closeAboutModal();
        }
    });

    // ==========================================
    // MOBILE SIDEBAR
    // ==========================================

    function openSidebar() {
        sidebar?.classList.add("active", "open");
        if (window.matchMedia("(min-width: 801px)").matches) {
            document.querySelector(".app-container")?.classList.add("sidebar-open");
        }
        mobileOverlay?.classList.add("active", "show");
        menuButton?.setAttribute("aria-expanded", "true");
        menuButton?.setAttribute("aria-label", "Close menu");
    }

    window.addEventListener("resize", () => {
        if (!window.matchMedia("(min-width: 801px)").matches) {
            document.querySelector(".app-container")?.classList.remove("sidebar-open");
        } else if (sidebar?.classList.contains("open")) {
            document.querySelector(".app-container")?.classList.add("sidebar-open");
        }
    });

    menuButton?.addEventListener("click", () => {
        const isOpen = sidebar?.classList.contains("open") || sidebar?.classList.contains("active");
        if (isOpen) closeSidebar(); else openSidebar();
    });
    sidebarCloseButton?.addEventListener("click", closeSidebar);

    mobileOverlay?.addEventListener(
        "click",
        closeSidebar
    );

    // ==========================================
    // KEYBOARD
    // ==========================================

    document.addEventListener("keydown", event => {
        if (event.key === "Escape") {
            closeAboutModal();
            closeSettingsModal();
            closeSidebar();
            closeUploadMenu();
        }
    });

    // ==========================================
    // INITIALIZE
    // ==========================================

    render();
    renderFilePreviews();
    loadChats();
});
