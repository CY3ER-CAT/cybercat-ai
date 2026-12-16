"""Native desktop control. One adapter per OS behind the same interface."""
import subprocess
import time
from pathlib import Path

from app.core.config import IS_MAC, IS_WINDOWS


class Unsupported(RuntimeError):
    pass


class DesktopAdapter:
    def permissions(self) -> dict:
        raise Unsupported("Computer control is not available on this operating system")

    request_permissions = windows = front_app = ui_tree = screenshot = ocr = click = scroll = drag = type_text = \
        hotkey = open_app = quit_app = press = lambda self, *a, **k: self.permissions()


KEYS = {"return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51, "escape": 53, "esc": 53,
        "left": 123, "right": 124, "down": 125, "up": 126, "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
        "forwarddelete": 117, "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f11": 103, "f12": 111}
LETTERS = dict(zip("asdfhgzxcvbqweryt123465=97-80]ou[ip", [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 18,
               19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35], strict=True))
LETTERS |= {"l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50}


class MacAutomationAdapter(DesktopAdapter):
    def permissions(self) -> dict:
        import ApplicationServices as AS
        import Quartz
        return {"accessibility": bool(AS.AXIsProcessTrusted()),
                "screen_recording": bool(Quartz.CGPreflightScreenCaptureAccess())}

    def request_permissions(self) -> dict:
        import ApplicationServices as AS
        import Quartz
        AS.AXIsProcessTrustedWithOptions({AS.kAXTrustedCheckOptionPrompt: True})
        Quartz.CGRequestScreenCaptureAccess()
        return self.permissions()

    def _need(self, name: str) -> None:
        if not self.permissions()[name]:
            label = name.replace("_", " ").title()
            raise PermissionError(f"macOS has not granted {label}. Enable it in System Settings > Privacy & Security.")

    def windows(self) -> list[dict]:
        import Quartz
        options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
        return [{"app": w.get("kCGWindowOwnerName", ""), "title": w.get("kCGWindowName", "") or "",
                 "pid": int(w["kCGWindowOwnerPID"]), "bounds": {k: int(v) for k, v in w["kCGWindowBounds"].items()}}
                for w in Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID)
                if w.get("kCGWindowLayer") == 0]

    def front_app(self) -> str:
        # Not NSWorkspace: it keeps its first answer in a program without a Cocoa event loop, such as this one.
        import Quartz as Q
        windows = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID)
        return next((str(w.get("kCGWindowOwnerName", "")) for w in windows if w.get("kCGWindowLayer") == 0 and w.get("kCGWindowAlpha", 1) > 0.1), "")

    def name_at(self, x: int, y: int) -> str:
        """The real name of whatever is at a position, empty if the app does not say."""
        import ApplicationServices as AS
        error, element = AS.AXUIElementCopyElementAtPosition(AS.AXUIElementCreateSystemWide(), float(x), float(y), None)
        if error:
            return ""
        names = (AS.AXUIElementCopyAttributeValue(element, a, None) for a in ("AXTitle", "AXDescription", "AXValue", "AXPlaceholderValue"))
        return next((str(value)[:200] for error, value in names if not error and isinstance(value, str) and value.strip()), "")

    def ui_tree(self, limit: int = 200) -> list[dict]:
        """Labelled controls of the front window, read through the accessibility API."""
        import ApplicationServices as AS
        from AppKit import NSWorkspace
        self._need("accessibility")

        def get(element, name):
            error, value = AS.AXUIElementCopyAttributeValue(element, name, None)
            return value if error == 0 else None

        app = AS.AXUIElementCreateApplication(NSWorkspace.sharedWorkspace().frontmostApplication().processIdentifier())
        root = get(app, "AXFocusedWindow") or get(app, "AXMainWindow")
        out, queue, seen = [], [root] if root else [], 0
        while queue and len(out) < limit and seen < 3000:
            element, seen = queue.pop(0), seen + 1
            queue += list(get(element, "AXChildren") or [])
            role = str(get(element, "AXRole") or "")
            label = next((str(v) for v in (get(element, a) for a in ("AXTitle", "AXDescription", "AXPlaceholderValue"))
                          if v), "")
            if get(element, "AXSubrole") == "AXSecureTextField":
                label = label or "password field"
            elif not label and role == "AXStaticText":
                label = str(get(element, "AXValue") or "")
            position, size = get(element, "AXPosition"), get(element, "AXSize")
            if not label or position is None or size is None:
                continue
            _, point = AS.AXValueGetValue(position, AS.kAXValueCGPointType, None)
            _, area = AS.AXValueGetValue(size, AS.kAXValueCGSizeType, None)
            out.append({"role": role.removeprefix("AX"), "label": label[:120],
                        "x": int(point.x + area.width / 2), "y": int(point.y + area.height / 2)})
        return out

    def screenshot(self, path: Path) -> None:
        self._need("screen_recording")
        subprocess.run(["/usr/sbin/screencapture", "-x", "-m", str(path)], check=True, timeout=15)
        import Quartz
        width = int(Quartz.CGDisplayBounds(Quartz.CGMainDisplayID()).size.width)
        # One image pixel per screen point, so coordinates in the image can be clicked directly.
        subprocess.run(["/usr/bin/sips", "--resampleWidth", str(width), str(path)], check=True, timeout=15,
                       capture_output=True)

    def ocr(self, path: Path) -> list[dict]:
        import Quartz
        import Vision
        from Foundation import NSURL
        source = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(path)), None)
        image = Quartz.CGImageSourceCreateImageAtIndex(source, 0, None)
        width, height = Quartz.CGImageGetWidth(image), Quartz.CGImageGetHeight(image)
        request = Vision.VNRecognizeTextRequest.alloc().init()
        ok, error = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(image, None).performRequests_error_(
            [request], None)
        if not ok:
            raise RuntimeError(f"Text recognition failed: {error}")
        out = []
        for item in request.results() or []:
            box = item.boundingBox()
            out.append({"text": str(item.topCandidates_(1)[0].string()),
                        "x": int((box.origin.x + box.size.width / 2) * width),
                        "y": int((1 - box.origin.y - box.size.height / 2) * height)})
        return out

    def _mouse(self, kind, x, y, button=0, clicks=1):
        import Quartz
        event = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), button)
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, clicks)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.03)

    def click(self, x: int, y: int, button: str = "left", count: int = 1) -> None:
        import Quartz as Q
        self._need("accessibility")
        down, up, number = ((Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp, 1) if button == "right"
                            else (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp, 0))
        self._mouse(Q.kCGEventMouseMoved, x, y)
        for n in range(1, count + 1):
            self._mouse(down, x, y, number, n)
            self._mouse(up, x, y, number, n)

    def drag(self, x: int, y: int, to_x: int, to_y: int) -> None:
        import Quartz as Q
        self._need("accessibility")
        self._mouse(Q.kCGEventLeftMouseDown, x, y)
        try:
            for step in range(1, 16):
                self._mouse(Q.kCGEventLeftMouseDragged, x + (to_x - x) * step / 15, y + (to_y - y) * step / 15)
        finally:
            self._mouse(Q.kCGEventLeftMouseUp, to_x, to_y)

    def scroll(self, lines: int) -> None:
        import Quartz as Q
        self._need("accessibility")
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitLine, 1, lines))

    def type_text(self, text: str) -> None:
        import Quartz as Q
        self._need("accessibility")
        for char in text:
            for down in (True, False):
                event = Q.CGEventCreateKeyboardEvent(None, 0, down)
                Q.CGEventKeyboardSetUnicodeString(event, len(char.encode("utf-16-le")) // 2, char)
                Q.CGEventPost(Q.kCGHIDEventTap, event)
            time.sleep(0.008)

    def hotkey(self, keys: list[str]) -> None:
        import Quartz as Q
        self._need("accessibility")
        flags = {"cmd": Q.kCGEventFlagMaskCommand, "ctrl": Q.kCGEventFlagMaskControl,
                 "alt": Q.kCGEventFlagMaskAlternate, "shift": Q.kCGEventFlagMaskShift}
        *modifiers, key = [k.lower() for k in keys]
        code = KEYS.get(key, LETTERS.get(key))
        if code is None or any(m not in flags for m in modifiers):
            raise ValueError(f"Unknown shortcut: {'+'.join(keys)}")
        mask = 0
        for m in modifiers:
            mask |= flags[m]
        for down in (True, False):
            event = Q.CGEventCreateKeyboardEvent(None, code, down)
            Q.CGEventSetFlags(event, mask)
            Q.CGEventPost(Q.kCGHIDEventTap, event)

    def open_app(self, name: str) -> None:
        result = subprocess.run(["/usr/bin/open", "-a", name], capture_output=True, text=True, timeout=20)
        if result.returncode:
            raise ValueError(result.stderr.strip() or f"Could not open {name}")

    def open_url(self, url: str, browser: str | None) -> None:
        result = subprocess.run(["/usr/bin/open", *(["-a", browser] if browser else []), url], capture_output=True, text=True, timeout=20)
        if result.returncode:
            raise ValueError(f"{browser} is not installed" if browser else result.stderr.strip() or "No browser answered")

    def quit_app(self, name: str) -> None:
        from AppKit import NSWorkspace
        for app in NSWorkspace.sharedWorkspace().runningApplications():
            if str(app.localizedName()).lower() == name.lower():
                app.terminate()  # polite quit: the app can still ask about unsaved work
                return
        raise ValueError(f"{name} is not running")


class WindowsAutomationAdapter(DesktopAdapter):
    """UI Automation through pywinauto. Written against its documented API; not yet run on Windows."""

    def permissions(self) -> dict:
        return {"accessibility": True, "screen_recording": True}

    request_permissions = permissions

    @staticmethod
    def _desktop():
        from pywinauto import Desktop
        return Desktop(backend="uia")

    def windows(self) -> list[dict]:
        out = []
        for w in self._desktop().windows():
            box = w.rectangle()
            out.append({"app": w.element_info.class_name, "title": w.window_text(), "pid": w.process_id(),
                        "bounds": {"X": box.left, "Y": box.top, "Width": box.width(), "Height": box.height()}})
        return out

    @staticmethod
    def _front():
        import win32gui
        from pywinauto import Desktop
        return Desktop(backend="uia").window(handle=win32gui.GetForegroundWindow()).wrapper_object()

    def front_app(self) -> str:
        return self._front().window_text()

    def name_at(self, x: int, y: int) -> str:
        return ""  # unknown here, so a click is confirmed

    def ui_tree(self, limit: int = 200) -> list[dict]:
        out = []
        for e in self._front().descendants():
            label, box = e.window_text(), e.rectangle()
            if label:
                out.append({"role": e.element_info.control_type, "label": label[:120],
                            "x": box.mid_point().x, "y": box.mid_point().y})
            if len(out) >= limit:
                break
        return out

    def screenshot(self, path: Path) -> None:
        from PIL import ImageGrab
        ImageGrab.grab().save(path)

    def ocr(self, path: Path) -> list[dict]:
        raise Unsupported("OCR on Windows is not implemented yet; use the UI tree")

    def click(self, x, y, button="left", count=1) -> None:
        from pywinauto import mouse
        for _ in range(count):
            mouse.click(button=button, coords=(x, y))

    def drag(self, x, y, to_x, to_y) -> None:
        from pywinauto import mouse
        mouse.press(coords=(x, y))
        mouse.move(coords=(to_x, to_y))
        mouse.release(coords=(to_x, to_y))

    def scroll(self, lines) -> None:
        import win32api
        from pywinauto import mouse
        mouse.scroll(coords=win32api.GetCursorPos(), wheel_dist=lines)

    def type_text(self, text) -> None:
        from pywinauto.keyboard import send_keys
        escaped = "".join("{" + c + "}" if c in "+^%~(){}[]" else c for c in text)
        send_keys(escaped, with_spaces=True, with_newlines=True, with_tabs=True)

    def hotkey(self, keys) -> None:
        from pywinauto.keyboard import send_keys
        modifiers = {"ctrl": "^", "alt": "%", "shift": "+"}
        *mods, key = [k.lower() for k in keys]
        if any(m not in modifiers for m in mods):
            raise ValueError("Use ctrl, alt and shift on Windows")
        send_keys("".join(modifiers[m] for m in mods) + (key if len(key) == 1 else "{" + key.upper() + "}"))

    def open_app(self, name) -> None:
        import os
        if any(c in name for c in '\\/:*?"<>|&'):
            raise ValueError("Use an application name, not a path")
        os.startfile(name)

    def open_url(self, url, browser) -> None:
        import os
        programs = {"Brave Browser": "brave.exe", "Google Chrome": "chrome.exe", "Firefox": "firefox.exe", "Microsoft Edge": "msedge.exe"}
        if browser is None:
            os.startfile(url)
        elif browser in programs:
            os.startfile(programs[browser], arguments=url)
        else:
            raise ValueError(f"{browser} is not available on Windows")

    def quit_app(self, name) -> None:
        for w in self._desktop().windows():
            if name.lower() in w.window_text().lower():
                w.close()
                return
        raise ValueError(f"{name} is not running")


adapter: DesktopAdapter = (MacAutomationAdapter() if IS_MAC else WindowsAutomationAdapter() if IS_WINDOWS
                           else DesktopAdapter())


def with_access(work, args):
    """Run work(args), which controls the screen. macOS does not tell a running program that Accessibility was just switched on,
    but a new process sees it, so without access here the work is done in a new one."""
    if not IS_MAC or adapter.permissions()["accessibility"]:
        return work(args)
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context
    with ProcessPoolExecutor(1, mp_context=get_context("spawn")) as pool:
        return pool.submit(work, args).result(55)
