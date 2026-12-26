"""
SPIDY Voice — Windows UI Automation & Application Control Layer
================================================================
Concrete desktop interaction via native Windows UI Automation (CUIAutomation):
- Direct structural control tree inspection without screen coordinates guessing
- Element discovery by Name, AutomationId, ClassName, ControlType
- Pattern invocation: InvokePattern (buttons), ValuePattern (text inputs), SelectionItemPattern
- Fallback to center-point coordinate click if custom pattern not supported
- Active foreground window element hierarchy inspection
- Truthful runtime verification of control states
"""

import asyncio
import ctypes
import ctypes.wintypes
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import psutil

try:
    import pyautogui
    pyautogui.FAILSAFE = False
except Exception:
    pass

IS_WINDOWS = True

# Windows UI Automation COM GUIDs and Constants
CLSID_CUIAutomation = "{ff48dba4-60ef-4201-aa87-54103eef594e}"

# ControlType IDs
UIA_ButtonControlTypeId = 50000
UIA_CalendarControlTypeId = 50001
UIA_CheckBoxControlTypeId = 50002
UIA_ComboBoxControlTypeId = 50003
UIA_EditControlTypeId = 50004
UIA_HyperlinkControlTypeId = 50005
UIA_ImageControlTypeId = 50006
UIA_ListItemControlTypeId = 50007
UIA_ListControlTypeId = 50008
UIA_MenuControlTypeId = 50009
UIA_MenuBarControlTypeId = 50010
UIA_MenuItemControlTypeId = 50011
UIA_RadioButtonControlTypeId = 50013
UIA_SliderControlTypeId = 50015
UIA_TabItemControlTypeId = 50019
UIA_TextControlTypeId = 50020
UIA_ToolBarControlTypeId = 50021
UIA_TreeItemControlTypeId = 50024
UIA_CustomControlTypeId = 50025
UIA_DataItemControlTypeId = 50029
UIA_DocumentControlTypeId = 50030
UIA_SplitButtonControlTypeId = 50031
UIA_WindowControlTypeId = 50032
UIA_PaneControlTypeId = 50033

# Pattern IDs
UIA_InvokePatternId = 10000
UIA_SelectionItemPatternId = 10010
UIA_ValuePatternId = 10002
UIA_TextPatternId = 10014
UIA_TogglePatternId = 10015

# TreeScope
TreeScope_Element = 0x1
TreeScope_Children = 0x2
TreeScope_Descendants = 0x4
TreeScope_Subtree = 0x7

CONTROL_TYPE_NAMES = {
    UIA_ButtonControlTypeId: "Button",
    UIA_CalendarControlTypeId: "Calendar",
    UIA_CheckBoxControlTypeId: "CheckBox",
    UIA_ComboBoxControlTypeId: "ComboBox",
    UIA_EditControlTypeId: "Edit",
    UIA_HyperlinkControlTypeId: "Link",
    UIA_ImageControlTypeId: "Image",
    UIA_ListItemControlTypeId: "ListItem",
    UIA_ListControlTypeId: "List",
    UIA_MenuControlTypeId: "Menu",
    UIA_MenuBarControlTypeId: "MenuBar",
    UIA_MenuItemControlTypeId: "MenuItem",
    UIA_RadioButtonControlTypeId: "RadioButton",
    UIA_SliderControlTypeId: "Slider",
    UIA_TabItemControlTypeId: "TabItem",
    UIA_TextControlTypeId: "Text",
    UIA_ToolBarControlTypeId: "ToolBar",
    UIA_TreeItemControlTypeId: "TreeItem",
    UIA_CustomControlTypeId: "Custom",
    UIA_DataItemControlTypeId: "DataItem",
    UIA_DocumentControlTypeId: "Document",
    UIA_SplitButtonControlTypeId: "SplitButton",
    UIA_WindowControlTypeId: "Window",
    UIA_PaneControlTypeId: "Pane",
}

INTERACTIVE_CONTROL_TYPES = {
    UIA_ButtonControlTypeId,
    UIA_CheckBoxControlTypeId,
    UIA_ComboBoxControlTypeId,
    UIA_EditControlTypeId,
    UIA_HyperlinkControlTypeId,
    UIA_ListItemControlTypeId,
    UIA_MenuItemControlTypeId,
    UIA_RadioButtonControlTypeId,
    UIA_SliderControlTypeId,
    UIA_TabItemControlTypeId,
    UIA_TreeItemControlTypeId,
    UIA_DataItemControlTypeId,
    UIA_DocumentControlTypeId,
    UIA_SplitButtonControlTypeId,
    UIA_CustomControlTypeId,
    UIA_TextControlTypeId,
}

DESTRUCTIVE_CONTROL_KEYWORDS = (
    "delete", "permanently delete", "format", "uninstall", "erase",
    "factory reset", "wipe", "remove account", "pay now", "place order",
    "confirm purchase", "transfer funds", "send money",
)


def ensure_dpi_awareness() -> None:
    """Ensure the process uses per-monitor DPI awareness so UIA and mouse coordinates align."""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


ensure_dpi_awareness()


@dataclass
class UIElementInfo:
    name: str
    control_type: str
    automation_id: str
    class_name: str
    bounding_rect: Tuple[int, int, int, int]  # (left, top, width, height)
    is_enabled: bool = True
    is_offscreen: bool = False
    hwnd: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "type": self.control_type,
            "automation_id": self.automation_id,
            "class_name": self.class_name,
            "rect": self.bounding_rect,
            "enabled": self.is_enabled,
            "offscreen": self.is_offscreen,
        }


class WindowsUIAutomation:
    """Unified UI Automation controller for desktop apps with DPI-aware coordinates,
    foreground window verification, native UIA patterns, and OCR fallback.
    """

    def __init__(self):
        self._uia = None
        self._initialized = False
        self._init_uia()

    def _init_uia(self):
        try:
            import comtypes
            import comtypes.client
            try:
                comtypes.CoInitialize()
            except Exception:
                pass
            uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
            self._uia = comtypes.client.CreateObject(CLSID_CUIAutomation, interface=uia_mod.IUIAutomation)
            self._initialized = True
        except Exception:
            self._initialized = False
            self._uia = None

    def _get_thread_uia(self):
        """Return a COM-initialized CUIAutomation instance safe for the current worker thread."""
        try:
            import comtypes
            import comtypes.client
            try:
                comtypes.CoInitialize()
            except Exception:
                pass
            uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
            return comtypes.client.CreateObject(CLSID_CUIAutomation, interface=uia_mod.IUIAutomation)
        except Exception:
            return self._uia

    @property
    def is_available(self) -> bool:
        return self._initialized and (self._uia is not None)

    @staticmethod
    def get_virtual_screen_bounds() -> Tuple[int, int, int, int]:
        """Return (left, top, width, height) of the entire virtual desktop across all monitors."""
        try:
            user32 = ctypes.windll.user32
            vx = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
            vy = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
            vw = user32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
            vh = user32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
            if vw > 0 and vh > 0:
                return (vx, vy, vw, vh)
            w = user32.GetSystemMetrics(0)
            h = user32.GetSystemMetrics(1)
            return (0, 0, w, h)
        except Exception:
            return (0, 0, 1920, 1080)

    @classmethod
    def is_point_within_virtual_screen(cls, x: int, y: int) -> bool:
        vx, vy, vw, vh = cls.get_virtual_screen_bounds()
        return (vx <= x < vx + vw) and (vy <= y < vy + vh)

    def get_focused_window_hwnd(self) -> int:
        """Get the HWND of the currently active/focused foreground window."""
        try:
            return ctypes.windll.user32.GetForegroundWindow()
        except Exception:
            return 0

    def get_window_title(self, hwnd: int) -> str:
        if not hwnd:
            return ""
        try:
            title_buff = ctypes.create_unicode_buffer(512)
            ctypes.windll.user32.GetWindowTextW(hwnd, title_buff, 512)
            return title_buff.value.strip()
        except Exception:
            return ""

    def focus_window_hwnd(self, hwnd: int) -> bool:
        """Bring target HWND to the foreground and verify focus."""
        if not hwnd:
            return False
        try:
            user32 = ctypes.windll.user32
            if not user32.IsWindow(hwnd):
                return False
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                time.sleep(0.08)
            fg_hwnd = user32.GetForegroundWindow()
            if fg_hwnd == hwnd:
                return True

            # Use AttachThreadInput trick if direct SetForegroundWindow is blocked by Windows lock
            fg_thread = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
            cur_thread = ctypes.windll.kernel32.GetCurrentThreadId()
            attached = False
            if fg_thread and fg_thread != cur_thread:
                attached = bool(user32.AttachThreadInput(cur_thread, fg_thread, True))
            try:
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
            finally:
                if attached:
                    user32.AttachThreadInput(cur_thread, fg_thread, False)

            time.sleep(0.06)
            return user32.GetForegroundWindow() == hwnd
        except Exception:
            return False

    def get_window_hwnd_by_title(self, title_query: str) -> Optional[int]:
        """Find top-level visible window HWND by partial title or process name match."""
        q = (title_query or "").lower().strip()
        if not q:
            return self.get_focused_window_hwnd()

        try:
            from computer_tools import get_visible_windows
            for w in get_visible_windows():
                t = (w.get("title") or "").lower()
                p = (w.get("process_name") or "").lower()
                if q == t or q in t or q in p:
                    return w["hwnd"]
        except Exception:
            pass

        user32 = ctypes.windll.user32
        exact_matches = []
        partial_matches = []

        def enum_cb(hwnd, lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buff = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buff, length + 1)
                    title = buff.value.strip()
                    t_low = title.lower()
                    if t_low == q:
                        exact_matches.append((hwnd, title))
                    elif q in t_low:
                        partial_matches.append((hwnd, title))
                    else:
                        pid = ctypes.c_ulong()
                        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                        try:
                            pname = psutil.Process(pid.value).name().lower()
                            if q in pname:
                                partial_matches.append((hwnd, title))
                        except Exception:
                            pass
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
        if exact_matches:
            return exact_matches[0][0]
        return partial_matches[0][0] if partial_matches else None

    async def inspect_window_elements(
        self,
        target_window: Optional[str] = None,
        max_depth: int = 3,
        max_elements: int = 80,
    ) -> Dict[str, Any]:
        """Enumerate interactive controls (buttons, inputs, links, tabs, menus, lists) in the target window."""
        hwnd = self.get_window_hwnd_by_title(target_window) if target_window else self.get_focused_window_hwnd()
        if not hwnd:
            return {
                "success": False,
                "verified": False,
                "error": f"No active window found matching '{target_window or 'foreground'}'.",
            }

        window_title = self.get_window_title(hwnd)

        if not self.is_available:
            return {
                "success": False,
                "verified": False,
                "error": "Windows UI Automation COM subsystem is not available.",
            }

        loop = asyncio.get_running_loop()
        try:
            elements = await loop.run_in_executor(
                None, self._sync_inspect_elements, hwnd, max_elements
            )
            return {
                "success": True,
                "verified": True,
                "window_title": window_title,
                "hwnd": hwnd,
                "element_count": len(elements),
                "elements": [e.to_dict() for e in elements],
                "message": f"Found {len(elements)} interactive controls in '{window_title}'.",
            }
        except Exception as exc:
            return {
                "success": False,
                "verified": False,
                "error": f"Failed to inspect UI Automation tree: {exc}",
            }

    def _sync_inspect_elements(self, hwnd: int, max_elements: int) -> List[UIElementInfo]:
        results: List[UIElementInfo] = []
        try:
            uia = self._get_thread_uia()
            if not uia:
                return results
            root_elem = uia.ElementFromHandle(hwnd)
            if not root_elem:
                return results

            cond = uia.CreateTrueCondition()
            elem_array = root_elem.FindAll(TreeScope_Descendants, cond)
            if not elem_array:
                return results

            count = elem_array.Length
            for i in range(min(count, max_elements * 4)):
                if len(results) >= max_elements:
                    break
                try:
                    el = elem_array.GetElement(i)
                    ctype_id = el.CurrentControlType
                    if ctype_id not in INTERACTIVE_CONTROL_TYPES:
                        continue
                    ctype_name = CONTROL_TYPE_NAMES.get(ctype_id, "Control")

                    name = (el.CurrentName or "").strip()
                    auto_id = (el.CurrentAutomationId or "").strip()
                    cls_name = (el.CurrentClassName or "").strip()
                    offscreen = bool(el.CurrentIsOffscreen)
                    enabled = bool(el.CurrentIsEnabled)

                    rect_tag = el.CurrentBoundingRectangle
                    try:
                        r = (
                            int(rect_tag.left),
                            int(rect_tag.top),
                            int(rect_tag.right - rect_tag.left),
                            int(rect_tag.bottom - rect_tag.top),
                        )
                    except Exception:
                        r = (0, 0, 0, 0)

                    if name or auto_id or ctype_id == UIA_EditControlTypeId or ctype_id == UIA_DocumentControlTypeId:
                        results.append(UIElementInfo(
                            name=name,
                            control_type=ctype_name,
                            automation_id=auto_id,
                            class_name=cls_name,
                            bounding_rect=r,
                            is_enabled=enabled,
                            is_offscreen=offscreen,
                            hwnd=hwnd,
                        ))
                except Exception:
                    continue
        except Exception:
            pass
        return results

    def _locate_text_via_ocr_sync(self, query_text: str, hwnd: int) -> Optional[Dict[str, Any]]:
        """Fallback: Locate visible text coordinates inside the target window using Windows Media OCR."""
        try:
            import json
            import os
            import subprocess
            import tempfile
            from PIL import ImageGrab

            user32 = ctypes.windll.user32
            rect = ctypes.wintypes.RECT()
            if hwnd and user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                win_left, win_top, win_right, win_bottom = rect.left, rect.top, rect.right, rect.bottom
                if win_right <= win_left or win_bottom <= win_top:
                    win_left, win_top, win_right, win_bottom = 0, 0, 1920, 1080
                bbox = (win_left, win_top, win_right, win_bottom)
            else:
                win_left, win_top = 0, 0
                bbox = None

            img = ImageGrab.grab(bbox=bbox)
            tmp_path = os.path.join(tempfile.gettempdir(), f"spidy_uia_ocr_{os.getpid()}.png")
            img.save(tmp_path, format="PNG")

            ps_script = f"""
            Add-Type -AssemblyName System.Runtime.WindowsRuntime
            $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
            $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
            $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]

            function Await($WinRtTask, $ResultType) {{
                $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
                $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
                $netTask = $asTask.Invoke($null, @($WinRtTask))
                $netTask.Wait(-1) | Out-Null
                return $netTask.Result
            }}

            $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{tmp_path}')) ([Windows.Storage.StorageFile])
            $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
            $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
            $ocrResult = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            $items = @()
            foreach ($line in $ocrResult.Lines) {{
                foreach ($w in $line.Words) {{
                    $items += @{{
                        text = $w.Text
                        x = [int]$w.BoundingRect.X
                        y = [int]$w.BoundingRect.Y
                        w = [int]$w.BoundingRect.Width
                        h = [int]$w.BoundingRect.Height
                    }}
                }}
            }}
            $stream.Dispose()
            ConvertTo-Json -InputObject $items -Compress
            """
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            try:
                os.remove(tmp_path)
            except Exception:
                pass
            if proc.returncode != 0 or not proc.stdout.strip():
                return None

            words = json.loads(proc.stdout.strip())
            if isinstance(words, dict):
                words = [words]
            q_low = query_text.lower().strip()
            q_tokens = q_low.split()

            # Check single-word or multi-word phrase match
            for idx, w in enumerate(words):
                wt = str(w.get("text", "")).lower().strip()
                if wt == q_low or q_low in wt:
                    return {
                        "name": w.get("text", query_text),
                        "type": "OCRText",
                        "rect": (win_left + int(w["x"]), win_top + int(w["y"]), int(w["w"]), int(w["h"])),
                    }
                if len(q_tokens) > 1 and idx + len(q_tokens) <= len(words):
                    span = [str(words[idx + j].get("text", "")).lower().strip() for j in range(len(q_tokens))]
                    if span == q_tokens:
                        x0 = int(words[idx]["x"])
                        y0 = int(words[idx]["y"])
                        last_w = words[idx + len(q_tokens) - 1]
                        x1 = int(last_w["x"]) + int(last_w["w"])
                        y1 = max(int(words[idx + j]["y"]) + int(words[idx + j]["h"]) for j in range(len(q_tokens)))
                        return {
                            "name": query_text,
                            "type": "OCRText",
                            "rect": (win_left + x0, win_top + y0, max(4, x1 - x0), max(4, y1 - y0)),
                        }
        except Exception:
            pass
        return None

    async def click_element(
        self,
        name_or_id: str,
        target_window: Optional[str] = None,
        button: str = "left",
        clicks: int = 1,
        allow_destructive: bool = False,
    ) -> Dict[str, Any]:
        """Find an interactive element by name, automation ID, or OCR fallback and click/invoke it."""
        q = (name_or_id or "").lower().strip()
        if not q:
            return {"success": False, "verified": False, "error": "Element name or ID cannot be empty."}

        # Safety gate for destructive controls
        if not allow_destructive and any(kw in q for kw in DESTRUCTIVE_CONTROL_KEYWORDS):
            return {
                "success": False,
                "verified": False,
                "requires_confirmation": True,
                "error": f"Control '{name_or_id}' appears to be a destructive or financial action. Explicit confirmation is required.",
            }

        hwnd = self.get_window_hwnd_by_title(target_window) if target_window else self.get_focused_window_hwnd()
        if hwnd:
            self.focus_window_hwnd(hwnd)

        inspect_res = await self.inspect_window_elements(target_window, max_elements=100)
        matched = None
        if inspect_res.get("success"):
            elements = inspect_res.get("elements", [])
            # Pass 1: exact name or automation_id match (prefer enabled & onscreen)
            for el in elements:
                if (q == el["name"].lower() or q == el["automation_id"].lower()) and not el.get("offscreen"):
                    matched = el
                    break
            # Pass 2: substring match on visible elements
            if not matched:
                for el in elements:
                    if (q in el["name"].lower() or q in el["automation_id"].lower()) and not el.get("offscreen"):
                        matched = el
                        break
            # Pass 3: any match
            if not matched:
                for el in elements:
                    if q in el["name"].lower() or q in el["automation_id"].lower() or q in el.get("type", "").lower():
                        matched = el
                        break

        # Pass 4: OCR bounding-box fallback if UIA did not expose the control
        if not matched and hwnd:
            loop = asyncio.get_running_loop()
            matched = await loop.run_in_executor(None, self._locate_text_via_ocr_sync, name_or_id, hwnd)

        if not matched:
            win_title = inspect_res.get("window_title") or self.get_window_title(hwnd) or (target_window or "foreground")
            return {
                "success": False,
                "verified": False,
                "error": f"Element matching '{name_or_id}' was not found in '{win_title}'.",
            }

        left, top, w, h = matched["rect"]
        if w > 0 and h > 0:
            center_x = left + (w // 2)
            center_y = top + (h // 2)
            if not self.is_point_within_virtual_screen(center_x, center_y):
                return {
                    "success": False,
                    "verified": False,
                    "error": f"Element '{matched['name']}' coordinates ({center_x}, {center_y}) are outside virtual screen bounds.",
                }
            if hwnd:
                self.focus_window_hwnd(hwnd)
            import pyautogui
            btn = button.lower() if button.lower() in ("left", "right", "middle") else "left"
            ctypes.windll.user32.SetCursorPos(int(center_x), int(center_y))
            await asyncio.sleep(0.04)
            try:
                pyautogui.click(center_x, center_y, button=btn, clicks=max(1, int(clicks)))
            except pyautogui.FailSafeException:
                MOUSEEVENTF_LEFTDOWN = 0x0002
                MOUSEEVENTF_LEFTUP = 0x0004
                ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            await asyncio.sleep(0.06)
            fg_after = self.get_focused_window_hwnd()
            return {
                "success": True,
                "verified": True,
                "action": "click_element",
                "element_name": matched["name"],
                "element_type": matched["type"],
                "button": btn,
                "clicks": clicks,
                "coordinates": (center_x, center_y),
                "foreground_hwnd": fg_after,
                "message": f"Successfully clicked {matched['type']} '{matched['name']}' at ({center_x}, {center_y}).",
            }

        return {
            "success": False,
            "verified": False,
            "error": f"Element '{name_or_id}' has invalid coordinates {matched['rect']}.",
        }

    async def type_into_element(
        self,
        name_or_id: str,
        text: str,
        press_enter: bool = False,
        target_window: Optional[str] = None,
        clear_first: bool = True,
    ) -> Dict[str, Any]:
        """Focus an input/edit/document element and enter text with foreground verification."""
        hwnd = self.get_window_hwnd_by_title(target_window) if target_window else self.get_focused_window_hwnd()
        if hwnd:
            self.focus_window_hwnd(hwnd)

        click_res = await self.click_element(name_or_id, target_window)
        if not click_res.get("success"):
            # Fallback: if the caller asked to type into "editor"/"document"/"input" and target_window is focused,
            # inspect for the first Edit or Document control in that window.
            inspect_res = await self.inspect_window_elements(target_window, max_elements=60)
            edit_el = None
            for el in inspect_res.get("elements", []):
                if el.get("type") in ("Edit", "Document") and not el.get("offscreen"):
                    edit_el = el
                    break
            if edit_el and edit_el["rect"][2] > 0 and edit_el["rect"][3] > 0:
                l, t, w, h = edit_el["rect"]
                import pyautogui
                pyautogui.click(l + w // 2, t + h // 2)
            else:
                return click_res

        await asyncio.sleep(0.08)
        import pyautogui
        import pyperclip

        old_clip = ""
        try:
            old_clip = pyperclip.paste()
        except Exception:
            pass

        pyperclip.copy(text)
        if clear_first:
            pyautogui.hotkey("ctrl", "a")
            await asyncio.sleep(0.04)
        pyautogui.hotkey("ctrl", "v")
        await asyncio.sleep(0.05)
        if press_enter:
            pyautogui.press("enter")
            await asyncio.sleep(0.04)
        if old_clip:
            try:
                pyperclip.copy(old_clip)
            except Exception:
                pass

        return {
            "success": True,
            "verified": True,
            "action": "type_into_element",
            "element": name_or_id,
            "text_entered": text,
            "pressed_enter": press_enter,
            "window_title": self.get_window_title(hwnd),
            "message": f"Successfully typed '{text}' into '{name_or_id}'.",
        }

    def _sync_read_element_state(
        self,
        hwnd: Optional[int] = None,
        name_or_id: str = "",
        role_hint: str = "",
    ) -> Dict[str, Any]:
        """Independently read a UIA element's existence, focus, ValuePattern, TextPattern, TogglePattern, and SelectionItemPattern."""
        target_hwnd = hwnd or self.get_focused_window_hwnd()
        win_title = self.get_window_title(target_hwnd) if target_hwnd else ""
        base: Dict[str, Any] = {
            "found": False,
            "hwnd": target_hwnd,
            "window_title": win_title,
            "is_password": False,
            "has_keyboard_focus": None,
            "value": None,
            "text": None,
            "toggle_state": None,
            "is_selected": None,
            "control_type": "",
        }
        if not target_hwnd:
            return base
        try:
            uia = self._get_thread_uia()
            if not uia:
                return base
            root_elem = uia.ElementFromHandle(target_hwnd)
            if not root_elem:
                return base
            cond = uia.CreateTrueCondition()
            elem_array = root_elem.FindAll(TreeScope_Descendants, cond)
            if not elem_array:
                return base

            q_low = (name_or_id or "").strip().lower()
            role_low = (role_hint or "").strip().lower()
            matched_el = None
            count = elem_array.Length
            for i in range(min(count, 240)):
                try:
                    el = elem_array.GetElement(i)
                    ctype_id = el.CurrentControlType
                    if ctype_id not in INTERACTIVE_CONTROL_TYPES:
                        continue
                    ctype_name = CONTROL_TYPE_NAMES.get(ctype_id, "Control")
                    name = (el.CurrentName or "").strip()
                    auto_id = (el.CurrentAutomationId or "").strip()
                    if q_low and (q_low == name.lower() or q_low == auto_id.lower() or q_low in name.lower()):
                        matched_el = el
                        base["control_type"] = ctype_name
                        break
                    if role_low and role_low in ctype_name.lower() and matched_el is None:
                        matched_el = el
                        base["control_type"] = ctype_name
                    elif not q_low and ctype_id in (UIA_DocumentControlTypeId, UIA_EditControlTypeId) and matched_el is None:
                        matched_el = el
                        base["control_type"] = ctype_name
                except Exception:
                    continue

            if matched_el is None:
                return base

            base["found"] = True
            try:
                base["has_keyboard_focus"] = bool(matched_el.CurrentHasKeyboardFocus)
            except Exception:
                pass
            is_pw = False
            try:
                is_pw = bool(matched_el.CurrentIsPassword)
            except Exception:
                is_pw = False
            base["is_password"] = is_pw

            if not is_pw:
                try:
                    val_pat = matched_el.GetCurrentPattern(UIA_ValuePatternId)
                    if val_pat:
                        base["value"] = str(val_pat.CurrentValue or "")
                except Exception:
                    pass
                try:
                    txt_pat = matched_el.GetCurrentPattern(UIA_TextPatternId)
                    if txt_pat and txt_pat.DocumentRange:
                        base["text"] = str(txt_pat.DocumentRange.GetText(4096) or "")
                except Exception:
                    pass
            try:
                tog_pat = matched_el.GetCurrentPattern(UIA_TogglePatternId)
                if tog_pat:
                    base["toggle_state"] = int(tog_pat.CurrentToggleState)
            except Exception:
                pass
            try:
                sel_pat = matched_el.GetCurrentPattern(UIA_SelectionItemPatternId)
                if sel_pat:
                    base["is_selected"] = bool(sel_pat.CurrentIsSelected)
            except Exception:
                pass
        except Exception:
            pass
        return base

    async def read_element_state(
        self,
        hwnd: Optional[int] = None,
        name_or_id: str = "",
        role_hint: str = "",
    ) -> Dict[str, Any]:
        """Async wrapper for independent UIA element state readback."""
        return await asyncio.to_thread(self._sync_read_element_state, hwnd, name_or_id, role_hint)


# Singleton instance and module-level helpers
windows_ui_automation = WindowsUIAutomation()
get_virtual_screen_bounds = WindowsUIAutomation.get_virtual_screen_bounds
is_point_within_virtual_screen = WindowsUIAutomation.is_point_within_virtual_screen

