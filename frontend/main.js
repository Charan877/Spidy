// SPIDY Voice — Frontend Client
const orb = document.getElementById('orb');
const status = document.getElementById('status');
const statusBadge = document.getElementById('status-badge');
const transcript = document.getElementById('transcript');
const textInput = document.getElementById('text-input');
const sendBtn = document.getElementById('send-btn');

let ws;
let audioQueue = [];
let webSpeechQueue = [];
let isPlaying = false;
let isSpeakingUtterance = false;
let audioUnlocked = false;
let currentAudio = null;
let cachedVoice = null;
let speechTimeoutId = null;
let speechCancelled = false;

// =============================================================================
// Centralized Voice & Speech Synthesis Configuration
// Easy to inspect, tune, or override
// =============================================================================
const VOICE_CONFIG = {
    // Spoken voice delivery parameters (calm, natural adult female assistant)
    rate: 1.0,                    // Conversational cadence (1.0 = natural normal speed)
    pitch: 1.0,                   // Natural adult pitch (1.0 = neutral natural frequency)
    volume: 1.0,                  // Full clarity
    pauseBetweenSentencesMs: 180, // Breathing pause between sentence chunks (ms)
    maxChunkChars: 180,           // Maximum character length per sentence chunk

    // Dynamic preference order for high-fidelity adult female voices (Windows & Chrome)
    preferredVoicePatterns: [
        /Jenny.*Natural/i,
        /Aria.*Natural/i,
        /Sonia.*Natural/i,
        /Libby.*Natural/i,
        /Google US English/i,
        /Microsoft Jenny/i,
        /Microsoft Aria/i,
        /Microsoft Zira/i,
        /Zira/i,
        /Samantha/i,
        /Victoria/i,
    ],

    // Strictly excluded male or legacy robotic default voices
    excludePatterns: [
        /David/i,
        /Mark/i,
        /George/i,
        /Guy/i,
        /Richard/i,
        /James/i,
        /Male/i,
    ],
};

// Unlock AudioContext and silent audio snippet on first user gesture
function unlockAudio() {
    if (!audioUnlocked) {
        try {
            const AudioCtx = window.AudioContext || window.webkitAudioContext;
            if (AudioCtx) {
                const ctx = new AudioCtx();
                if (ctx.state === 'suspended') {
                    ctx.resume();
                }
            }
        } catch (e) {}

        const silent = new Audio('data:audio/mp3;base64,SUQzBAAAAAAAI1RTU0UAAAAPAAADTGF2ZjU4Ljc2LjEwMAAAAAAAAAAAAAAA//tQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWGluZwAAAA8AAAACAAABhgC7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7//////////////////////////////////////////////////////////////////8AAAAATGF2YzU4LjEzAAAAAAAAAAAAAAAAJAAAAAAAAAAAAYZNIGPkAAAAAAAAAAAAAAAAAAAA//tQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWGluZwAAAA8AAAACAAABhgC7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7u7//////////////////////////////////////////////////////////////////8AAAAATGF2YzU4LjEzAAAAAAAAAAAAAAAAJAAAAAAAAAAAAYZNIGPkAAAAAAAAAAAAAAAAAAAA');
        silent.play().then(() => {
            audioUnlocked = true;
            console.log('[spidy] Audio playback context unlocked.');
        }).catch(() => {});
    }
}
document.addEventListener('click', unlockAudio, { once: false });
document.addEventListener('touchstart', unlockAudio, { once: false });
document.addEventListener('keydown', unlockAudio, { once: false });

function updateState(state, message) {
    if (orb) orb.className = state;
    if (statusBadge) {
        statusBadge.className = `state-badge ${state}`;
        statusBadge.textContent = state.toUpperCase();
    }
    if (status && message !== undefined) {
        status.textContent = message;
    }
}

// Stop all playing audio elements and Web Speech utterances cleanly
function stopAllSpeech() {
    speechCancelled = true;
    if (speechTimeoutId) {
        clearTimeout(speechTimeoutId);
        speechTimeoutId = null;
    }

    if (currentAudio) {
        try {
            currentAudio.pause();
            currentAudio.currentTime = 0;
        } catch (e) {}
        currentAudio = null;
    }
    audioQueue = [];
    webSpeechQueue = [];
    isPlaying = false;

    if (window.speechSynthesis) {
        try {
            window.speechSynthesis.cancel();
        } catch (e) {}
    }
    isSpeakingUtterance = false;
}

// Dynamic voice detection and selection based on centralized configuration
function pickNaturalFemaleVoice() {
    if (!window.speechSynthesis) return null;
    const voices = window.speechSynthesis.getVoices();
    if (!voices || voices.length === 0) return null;

    // Filter out excluded (male/robotic) voices
    const candidateVoices = voices.filter(v => {
        if (!v.lang.startsWith('en')) return false;
        return !VOICE_CONFIG.excludePatterns.some(pattern => pattern.test(v.name));
    });

    // 1. Try matching preferred voice patterns in order
    for (const pattern of VOICE_CONFIG.preferredVoicePatterns) {
        const found = candidateVoices.find(v => pattern.test(v.name));
        if (found) {
            cachedVoice = found;
            console.log(`[spidy:tts] Selected preferred voice: "${found.name}" (${found.lang})`);
            return found;
        }
    }

    // 2. Fallback: Any English candidate voice not matching male exclusions
    if (candidateVoices.length > 0) {
        cachedVoice = candidateVoices[0];
        console.log(`[spidy:tts] Fallback candidate voice selected: "${cachedVoice.name}" (${cachedVoice.lang})`);
        return cachedVoice;
    }

    // 3. Ultimate fallback: First available English voice
    const anyEnglish = voices.find(v => v.lang.startsWith('en')) || voices[0];
    cachedVoice = anyEnglish;
    console.log(`[spidy:tts] Default voice selected: "${anyEnglish.name}" (${anyEnglish.lang})`);
    return cachedVoice;
}

if (window.speechSynthesis) {
    window.speechSynthesis.onvoiceschanged = () => {
        pickNaturalFemaleVoice();
    };
    pickNaturalFemaleVoice();
}

// Split text into natural sentence-sized chunks at punctuation boundaries
function splitIntoNaturalChunks(text) {
    if (!text || text.length <= VOICE_CONFIG.maxChunkChars) {
        return [text.trim()];
    }

    // Match sentences ending in '.', '!', or '?' followed by space/end, or lines
    const rawSentences = text.match(/[^.!?\n]+[.!?\n]+(?:\s+|$)|[^.!?\n]+$/g) || [text];
    const chunks = [];
    let current = '';

    for (const s of rawSentences) {
        const trimmed = s.trim();
        if (!trimmed) continue;

        if (current && (current.length + trimmed.length > VOICE_CONFIG.maxChunkChars)) {
            chunks.push(current.trim());
            current = trimmed;
        } else {
            current = current ? `${current} ${trimmed}` : trimmed;
        }
    }
    if (current) {
        chunks.push(current.trim());
    }

    return chunks.length > 0 ? chunks : [text.trim()];
}

// Play sentence chunks sequentially with natural inter-sentence pauses
function playNextWebSpeechChunk() {
    if (speechCancelled || webSpeechQueue.length === 0) {
        isSpeakingUtterance = false;
        updateState('listening', 'Ready');
        setTimeout(startListening, 400);
        return;
    }

    const chunk = webSpeechQueue.shift();
    const utterance = new SpeechSynthesisUtterance(chunk);
    utterance.lang = 'en-US';
    utterance.rate = VOICE_CONFIG.rate;
    utterance.pitch = VOICE_CONFIG.pitch;
    utterance.volume = VOICE_CONFIG.volume;

    const voice = cachedVoice || pickNaturalFemaleVoice();
    if (voice) {
        utterance.voice = voice;
    }

    utterance.onend = () => {
        if (speechCancelled) return;
        if (webSpeechQueue.length > 0) {
            speechTimeoutId = setTimeout(playNextWebSpeechChunk, VOICE_CONFIG.pauseBetweenSentencesMs);
        } else {
            isSpeakingUtterance = false;
            updateState('listening', 'Ready');
            setTimeout(startListening, 400);
        }
    };

    utterance.onerror = (err) => {
        console.warn('[spidy:tts] SpeechSynthesis error on chunk:', err);
        if (speechCancelled) return;
        if (webSpeechQueue.length > 0) {
            speechTimeoutId = setTimeout(playNextWebSpeechChunk, 50);
        } else {
            isSpeakingUtterance = false;
            updateState('listening', 'Ready');
            setTimeout(startListening, 400);
        }
    };

    window.speechSynthesis.speak(utterance);
}

function speakWebSpeech(text, ttsStatus, ttsError, ttsErrorCode) {
    if (!window.speechSynthesis) {
        updateState('listening', 'Ready');
        setTimeout(startListening, 400);
        return;
    }

    stopAllSpeech();
    speechCancelled = false;

    if (isListening && recognition) {
        try { recognition.stop(); } catch(e) {}
        isListening = false;
    }

    // Prepare chunks
    webSpeechQueue = splitIntoNaturalChunks(text);
    isSpeakingUtterance = true;

    if (orb) orb.className = 'speaking';
    if (statusBadge) {
        statusBadge.className = 'state-badge fallback';
        statusBadge.textContent = 'SPEAKING (FALLBACK)';
    }
    if (status) {
        status.textContent = 'Speaking • Web Speech Fallback';
    }

    playNextWebSpeechChunk();
}

function connect() {
    ws = new WebSocket(`ws://${location.host}/ws`);

    ws.onopen = () => {
        console.log('[spidy] WebSocket connected.');
        updateState('connected', 'Connected. Speak or type to SPIDY.');
        ws.send(JSON.stringify({ text: 'SPIDY activate' }));
    };

    ws.onmessage = (event) => {
        const data = JSON.parse(event.data);

        if (data.type === 'status_change') {
            updateState(data.state, data.message);
        } else if (data.type === 'response') {
            const hasAudio = Boolean(data.audio && data.audio.length > 0);
            const provTag = data.provider ? `Provider: ${data.provider}` : '';
            const ttsTag = hasAudio ? 'ElevenLabs' : 'Web Speech Fallback';
            const fullTag = provTag ? `${provTag} • ${ttsTag}` : ttsTag;
            addTranscript('spidy', data.text, fullTag);

            if (data.provider) {
                console.log(`[spidy] Response generated by: ${data.provider}`);
            }

            // Prevent duplicate audio playback when backend already plays through host speakers
            const playedOnHost = Boolean(data.played_on_host || data.host_audio_played);
            if (playedOnHost) {
                console.log('[spidy] Audio already played through host speakers. Skipping duplicate browser playback.');
            } else if (hasAudio) {
                // Audio was synthesized and not played on host: play neural voice cleanly
                stopAllSpeech();
                queueAudio(data.audio);
            } else {
                // Web Speech Fallback only when not played on host
                if (data.tts_status === 'failed') {
                    console.warn(`[spidy:tts] Neural TTS unavailable (${data.tts_error_code || 'error'}): ${data.tts_error || 'Restricted'}`);
                }
                speakWebSpeech(data.spoken_text || data.text, data.tts_status, data.tts_error, data.tts_error_code);
            }
        }
    };

    ws.onclose = () => {
        updateState('error', 'Connection lost. Reconnecting in 3s...');
        setTimeout(connect, 3000);
    };
}

function queueAudio(base64Audio) {
    audioQueue.push(base64Audio);
    if (!isPlaying && !isSpeakingUtterance) {
        playNext();
    }
}

function playNext() {
    if (speechCancelled || audioQueue.length === 0) {
        isPlaying = false;
        currentAudio = null;
        updateState('listening', 'Ready');
        setTimeout(startListening, 400);
        return;
    }

    isPlaying = true;
    if (orb) orb.className = 'speaking';
    if (statusBadge) {
        statusBadge.className = 'state-badge speaking';
        statusBadge.textContent = 'SPEAKING (ELEVENLABS)';
    }
    if (status) {
        status.textContent = 'Speaking • ElevenLabs';
    }

    if (isListening && recognition) {
        try { recognition.stop(); } catch(e) {}
        isListening = false;
    }

    const b64 = audioQueue.shift();
    const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
    const blob = new Blob([bytes], { type: 'audio/mpeg' });
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    currentAudio = audio;

    const cleanupAndNext = () => {
        URL.revokeObjectURL(url);
        if (currentAudio === audio) {
            currentAudio = null;
        }
        playNext();
    };

    audio.onended = cleanupAndNext;
    audio.onerror = (e) => {
        console.error('[spidy:audio] Playback error:', e);
        cleanupAndNext();
    };

    audio.play().catch(() => {
        console.warn('[spidy:audio] Autoplay blocked, click anywhere to hear SPIDY audio.');
        updateState('idle', 'Click anywhere to hear SPIDY audio.');
        document.addEventListener('click', function retry() {
            document.removeEventListener('click', retry);
            audio.play().then(() => {
                if (statusBadge) {
                    statusBadge.className = 'state-badge speaking';
                    statusBadge.textContent = 'SPEAKING (ELEVENLABS)';
                }
                if (status) status.textContent = 'Speaking • ElevenLabs';
            }).catch(() => cleanupAndNext());
        });
    });
}

function sendMessage(text) {
    const clean = text.trim();
    if (!clean || !ws || ws.readyState !== WebSocket.OPEN) return;

    // Cancel any current or pending speech immediately
    stopAllSpeech();
    unlockAudio();

    addTranscript('user', clean);
    updateState('thinking', 'Processing...');
    ws.send(JSON.stringify({ text: clean }));
}

// Text Input Events
if (sendBtn && textInput) {
    // Immediate pointerdown feedback (apple-motion Kill Latency principle)
    sendBtn.addEventListener('pointerdown', () => {
        sendBtn.classList.add('is-pressed');
    });
    const removePressed = () => sendBtn.classList.remove('is-pressed');
    sendBtn.addEventListener('pointerup', removePressed);
    sendBtn.addEventListener('pointercancel', removePressed);
    sendBtn.addEventListener('pointerleave', removePressed);

    sendBtn.addEventListener('click', () => {
        sendMessage(textInput.value);
        textInput.value = '';
    });
    textInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            sendMessage(textInput.value);
            textInput.value = '';
        }
    });
}

// =============================================================================
// Speech Recognition with Silence Debouncing & Noise Immunity
// =============================================================================
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
let recognition;
let isListening = false;
let speechDebounceTimer = null;
let pendingTranscript = '';

if (SpeechRecognition) {
    recognition = new SpeechRecognition();
    recognition.lang = navigator.language || 'en-US';
    recognition.continuous = true;
    recognition.interimResults = true;

    recognition.onresult = (event) => {
        let interimText = '';
        for (let i = event.resultIndex; i < event.results.length; ++i) {
            const transcriptChunk = event.results[i][0].transcript;
            if (event.results[i].isFinal) {
                pendingTranscript = (pendingTranscript + ' ' + transcriptChunk).trim();
            } else {
                interimText = (interimText + ' ' + transcriptChunk).trim();
            }
        }

        const displaySnippet = interimText || pendingTranscript;
        if (displaySnippet && status) {
            status.textContent = `Heard: "${displaySnippet}..."`;
        }

        // Debounce finalized speech: require 650ms of quiet before sending command
        if (speechDebounceTimer) {
            clearTimeout(speechDebounceTimer);
        }

        speechDebounceTimer = setTimeout(() => {
            const textToSend = pendingTranscript.trim();
            pendingTranscript = '';

            // Ignore tiny noise snippets or accidental single-syllable bursts
            if (textToSend.length >= 3 && !/^(um|uh|ah|a|oh)$/i.test(textToSend)) {
                sendMessage(textToSend);
            }
        }, 650);
    };

    recognition.onend = () => {
        isListening = false;
        if (!isPlaying && !isSpeakingUtterance) {
            setTimeout(startListening, 300);
        }
    };

    recognition.onerror = (event) => {
        isListening = false;
        if (event.error === 'no-speech' || event.error === 'aborted') {
            if (!isPlaying && !isSpeakingUtterance) {
                setTimeout(startListening, 300);
            }
        } else if (event.error === 'not-allowed') {
            console.warn('[spidy] Microphone permission not allowed.');
            updateState('idle', 'Click the orb to enable microphone access.');
        } else {
            console.warn('[spidy] Recognition event:', event.error);
            setTimeout(startListening, 1000);
        }
    };
}

const enableBrowserSTT = false; // Python backend owns authoritative hardware mic capture

function startListening() {
    if (!enableBrowserSTT || isPlaying || isSpeakingUtterance || !recognition || isListening) return;
    try {
        recognition.start();
        isListening = true;
        updateState('listening', 'Listening for your command...');
    } catch (e) {}
}

if (orb) {
    orb.addEventListener('click', () => {
        unlockAudio();
        if (isPlaying || isSpeakingUtterance) {
            stopAllSpeech();
            updateState('listening', 'Speech stopped. Ready.');
            return;
        }
        if (isListening && recognition) {
            try { recognition.stop(); } catch (e) {}
            isListening = false;
            updateState('idle', 'Paused. Click or speak to resume.');
        } else {
            startListening();
        }
    });
}

function addTranscript(role, text, engineTag) {
    const div = document.createElement('div');
    div.className = `${role} transcript-entry`;
    if (role === 'user') {
        div.textContent = `You: ${text}`;
    } else {
        const tag = engineTag ? ` [${engineTag}]` : '';
        div.textContent = `SPIDY: ${text}${tag}`;
    }
    transcript.appendChild(div);
    transcript.scrollTop = transcript.scrollHeight;
}

connect();
