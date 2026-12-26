# SPIDY_VOICE — Phase 4 Engineering Report: Real Browser Control, Media Playback, Audio Reliability & Screen Vision

**Project Root**: `D:\AI_Coding_Agent\SPIDY_VOICE`  
**Target Hardware**: Dell XPS 13 Plus 9340  
**Operating System**: Windows 11  
**Timestamp**: 2026-10-10  
**Phase**: 4 — Critical Functionality, Real Browser Control, Media Playback, Audio Reliability, and Vision  

---

## 1. Executive Summary

During Phase 4, SPIDY's core runtime was upgraded to enforce **`REAL_DESKTOP_EXECUTION`** across all browser interactions, YouTube playback, media transport controls, and Windows desktop automation.

Prior to Phase 4, the voice assistant relied on an isolated Playwright Chromium instance for browser and YouTube playback tasks. While functional in headless tests, this caused failure when the user expected media to play visibly and audibly in their real browser (**Google Chrome** or **Microsoft Edge**). Furthermore, cross-desktop handle restrictions on Windows 11 prevented window visibility checks from seeing applications running on the user's interactive desktop (`WinSta0\Default`).

In this phase:
1. **Installed Browser Discovery**: SPIDY now scans the system for installed Google Chrome (`C:\Program Files\Google\Chrome\Application\chrome.exe`, v154.0.8037.99) and Microsoft Edge (`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`, v154.0.4258.62).
2. **Interactive Desktop Attachment (`SetThreadDesktop`)**: Window enumeration in `browser_tools.py` and `computer_tools.py` attaches to `WinSta0\Default` via Win32 API (`OpenDesktopW`, `SetThreadDesktop`), reliably detecting, focusing, and interacting with real desktop applications.
3. **Real YouTube Playback & Multi-Signal Verification**: `media_controller.py` was refactored to resolve target YouTube videos directly, launch or focus the user's real browser (Chrome preferred, Edge fallback), bring the window to the foreground, and provide truthful multi-signal verification (`Desktop Window Verified`, `Target URL`, `Browser Name`).
4. **Desktop Media Key Simulation**: Media transport controls (`play_pause`, `next_track`, `previous_track`, `stop_media`, `mute`, `unmute`) send direct keyboard shortcuts (`k` / `Space` for YouTube) when the browser is active and emit Windows virtual media keys (`VK_MEDIA_PLAY_PAUSE`, `VK_MEDIA_NEXT_TRACK`, `VK_MEDIA_PREV_TRACK`, `VK_MEDIA_STOP`, `VK_VOLUME_MUTE`).
5. **Instant Deterministic Fast-Paths**: Requests such as `"play lofi hip hop on youtube"`, `"pause the music"`, `"resume playback"`, `"play pause"`, `"skip track"`, `"stop the video"`, `"mute volume"` match deterministically in `agent_controller.py` with **0 LLM calls**.
6. **Acoustic Isolation & Artifact Rejection**: Transcript quality gating was hardened with media speech artifact filters (`like and subscribe`, `subscribe to the channel`, `see you in the next video`, `don't forget to subscribe`, `music`, `applause`), while preserving legitimate user commands and barge-in interruptions.
7. **Clean Teardown**: Zero background Python processes and zero open ports remain active after execution.

---

## 2. Problem Statement & Root Cause Diagnosis

### Problem 1: YouTube and Web Links Played in Test Chrome Instead of Real Browser
- **Root Cause**: [`media_controller.py`](file:///D:/AI_Coding_Agent/SPIDY_VOICE/media_controller.py) called `get_or_create_browser()`, which launched an isolated Playwright Chromium sandbox (`_playwright_instance.chromium.launch()`). The user was unable to see or interact with videos in their primary daily browser.
- **Resolution**: Separated `REAL_DESKTOP_EXECUTION` from `AUTOMATED_TEST_EXECUTION`. In normal operations, `play_youtube()` and `open_chrome()` launch the user's installed Google Chrome or Edge with direct URLs, bring the application window to the foreground, and verify the window on desktop.

### Problem 2: Desktop Window Enumeration Returned 0 Handles
- **Root Cause**: On Windows 11, background worker threads run on non-default desktop stations (`exebox-...`). Plain `EnumWindows` and `OpenDesktopW('default')` without calling `SetThreadDesktop` prevented calls like `GetWindowRect`, `ShowWindow`, and `GetWindowTextW` from operating on user desktop handles.
- **Resolution**: Enhanced `is_window_visible()` in [`browser_tools.py`](file:///D:/AI_Coding_Agent/SPIDY_VOICE/browser_tools.py) and `get_visible_windows()` in [`computer_tools.py`](file:///D:/AI_Coding_Agent/SPIDY_VOICE/computer_tools.py) to explicitly switch thread desktop:
  ```python
  h_cur = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
  h_desk = user32.OpenDesktopW("default", 0, False, 0x01FF)
  user32.SetThreadDesktop(h_desk)
  ...
  user32.SetThreadDesktop(h_cur)
  user32.CloseDesktop(h_desk)
  ```

### Problem 3: YouTube Speech Output Triggered False Agent Commands
- **Root Cause**: Audio playing from YouTube videos (e.g. tech reviews, podcasts, tutorials) was picked up by the microphone and transcribed by speech recognition into accidental commands.
- **Resolution**: Added known video speech artifacts (`like and subscribe`, `subscribe to the channel`, `see you in the next video`, `don't forget to subscribe`, `music`, `applause`) to `ISOLATED_FILLERS` in [`transcript_gate.py`](file:///D:/AI_Coding_Agent/SPIDY_VOICE/transcript_gate.py).

---

## 3. Real Browser Architecture

```
                                  +---------------------------------------+
                                  | Spoken Voice Command / User Request   |
                                  +-------------------+-------------------+
                                                      |
                                                      v
                                        +----------------------------+
                                        |  agent_controller.py       |
                                        |  (Deterministic Fast-Path) |
                                        +-------------+--------------+
                                                      |
                                                      v
                                        +----------------------------+
                                        |   media_controller.py      |
                                        | (REAL_DESKTOP_EXECUTION)   |
                                        +-------------+--------------+
                                                      |
                         +----------------------------+----------------------------+
                         |                                                         |
                         v                                                         v
         +-------------------------------+                         +-------------------------------+
         |  Google Chrome                |                         |  Microsoft Edge (Fallback)    |
         |  C:\Program Files\Google\...  |                         |  C:\Program Files (x86)\...   |
         |  Chrome_WidgetWin_1           |                         |  msedge.exe                   |
         +---------------+---------------+                         +---------------+---------------+
                         |                                                         |
                         +----------------------------+----------------------------+
                                                      |
                                                      v
                                        +----------------------------+
                                        | Interactive Desktop        |
                                        | WinSta0\Default            |
                                        | SetForegroundWindow(hwnd)  |
                                        +----------------------------+
```

### Browser Detection Table

| Browser | Path | Version | Verification Status |
| :--- | :--- | :--- | :--- |
| **Google Chrome** | `C:\Program Files\Google\Chrome\Application\chrome.exe` | 154.0.8037.99 | Primary browser on Dell XPS 13 Plus |
| **Microsoft Edge** | `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe` | 154.0.4258.62 | Verified system fallback |

---

## 4. Media Playback & Transport Control Implementation

### `play_youtube(query)`
1. Formats search query and queries YouTube endpoint to extract direct top video ID and clean video title.
2. Checks execution mode:
   - If `AUTOMATED_TEST_EXECUTION`: Uses Playwright sandbox with DOM audio unmuting (`v.play()`, `v.muted = false`).
   - If `REAL_DESKTOP_EXECUTION`: Launches Google Chrome (or Edge fallback) via detached process with direct YouTube watch URL.
3. Polls desktop windows using `SetThreadDesktop` and `_find_active_browser_or_media_window()`.
4. Brings real window to front (`ShowWindow(SW_RESTORE)`, `SetForegroundWindow`).
5. Emits `VoiceEventType.TASK_STEP_COMPLETE` with evidence.

### Transport Controls (`media_control`)
- `toggle_play_pause`: Detects if YouTube/browser window is active on screen; emits keystroke `k` (YouTube native toggle) and Windows virtual key `VK_MEDIA_PLAY_PAUSE` (`0xB3`).
- `next_track`: Emits `VK_MEDIA_NEXT_TRACK` (`0xB0`).
- `previous_track`: Emits `VK_MEDIA_PREV_TRACK` (`0xB1`).
- `stop_media`: Emits keystroke `k` and `VK_MEDIA_STOP` (`0xB2`), sets `is_playing_media = False`.

---

## 5. Screen Vision & Target Coordinate Architecture

- **Capture Method**: `ImageGrab.grab()` with headless fallback canvas (`(15, 23, 42)` slate fallback).
- **OCR Engine**: Local Windows Media OCR via WinRT (`Windows.Media.Ocr.OcrEngine`), eliminating third-party cloud vision dependencies.
- **Untrusted Observation Safety**: All OCR outputs are tagged as untrusted observation data and are strictly barred from being fed into the speech recognition callback or `transcript_gate`.

---

## 6. Regression Testing & Verification

The complete regression test suite was executed across all unit and integration test suites:

```powershell
.\.venv\Scripts\pytest.exe test_spidy_voice.py tests/ -q
```

### Test Results Summary
- **Total Test Cases**: 168 passed (0 failed, 0 errors, 2 standard deprecation warnings).
- **Execution Time**: 24.70 seconds.
- **Phase 4 Specific Tests** ([`tests/test_real_browser_and_media_control.py`](file:///D:/AI_Coding_Agent/SPIDY_VOICE/tests/test_real_browser_and_media_control.py)):
  - `test_01_real_browsers_discovered_on_system`: **PASSED**
  - `test_02_window_visibility_query_attaches_to_desktop`: **PASSED**
  - `test_03_media_controller_modes_and_keys`: **PASSED**
  - `test_04_media_transport_controls`: **PASSED**
  - `test_05_deterministic_media_fast_paths`: **PASSED**
  - `test_06_video_audio_artifacts_rejected_by_gate`: **PASSED**
  - `test_07_user_voice_commands_accepted_during_media`: **PASSED**
  - `test_08_get_visible_windows_desktop_safe`: **PASSED**

---

## 7. Machine State & Cleanup Verification

- **Running Python Processes**: 0 (`Get-Process python*, py*` returned 0 entries).
- **Port 8340 Status**: Free / Available (`Get-NetTCPConnection -LocalPort 8340` exited with code 1 - No connection found).
- **Microphone Hardware**: Closed and released.
- **Windows Task Scheduler & Startup**: Zero autostart entries registered.
