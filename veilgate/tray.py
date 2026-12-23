"""The icon near the Windows clock: state, keyboard shortcuts, messages.

    veilgate tray       started at login by the installer

- Keeps the server running, and starts it again if it stops.
- Ctrl+Alt+M masks what is on the clipboard (text, or a file copied in Explorer),
  Ctrl+Alt+R puts the real values back.
- Shows what happened in a small window of its own, and the state in the icon's text.

Written against the Windows API directly (ctypes): no window toolkit to ship, and the
clipboard answers in milliseconds instead of the second PowerShell takes to start.
"""

from __future__ import annotations

import contextlib
import ctypes
import subprocess
import threading
import time
from collections import deque
from ctypes import wintypes as w
from importlib import resources
from pathlib import Path

from . import local
from .settings import load, user_config_dir

CLASS_NAME = "VeilgateTray"
RESULT = ctypes.c_ssize_t
PROC = ctypes.WINFUNCTYPE(RESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class WNDCLASS(ctypes.Structure):
    _fields_ = [
        ("style", w.UINT), ("lpfnWndProc", PROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE), ("hIcon", w.HICON),
        ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH), ("lpszMenuName", w.LPCWSTR),
        ("lpszClassName", w.LPCWSTR),
    ]  # fmt: skip


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT),
        ("uCallbackMessage", w.UINT), ("hIcon", w.HICON), ("szTip", w.WCHAR * 128),
        ("dwState", w.DWORD), ("dwStateMask", w.DWORD), ("szInfo", w.WCHAR * 256),
        ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
        ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", w.HICON),
    ]  # fmt: skip


class COPYDATA(ctypes.Structure):
    _fields_ = [("dwData", w.WPARAM), ("cbData", w.DWORD), ("lpData", ctypes.c_void_p)]


def _declare(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args
    return fn


# Every handle is 64 bits wide: without these, ctypes cuts them to 32.
_declare(user32, "DefWindowProcW", RESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_declare(user32, "RegisterClassW", w.ATOM, ctypes.POINTER(WNDCLASS))
_declare(user32, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int,
         ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE,
         w.LPVOID)  # fmt: skip
_declare(user32, "DestroyWindow", w.BOOL, w.HWND)
_declare(user32, "FindWindowW", w.HWND, w.LPCWSTR, w.LPCWSTR)
_declare(user32, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_declare(user32, "SendMessageTimeoutW", RESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT,
         ctypes.POINTER(ctypes.c_size_t))  # fmt: skip
_declare(user32, "GetMessageW", ctypes.c_int, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
_declare(user32, "DispatchMessageW", RESULT, ctypes.POINTER(w.MSG))
_declare(user32, "PeekMessageW", w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
_declare(user32, "RegisterHotKey", w.BOOL, w.HWND, ctypes.c_int, w.UINT, w.UINT)
_declare(user32, "SetTimer", ctypes.c_size_t, w.HWND, ctypes.c_size_t, w.UINT, ctypes.c_void_p)
_declare(user32, "RegisterWindowMessageW", w.UINT, w.LPCWSTR)
_declare(user32, "LoadImageW", w.HANDLE, w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int,
         ctypes.c_int, w.UINT)  # fmt: skip
_declare(user32, "CreatePopupMenu", w.HMENU)
_declare(user32, "AppendMenuW", w.BOOL, w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR)
_declare(user32, "TrackPopupMenu", w.BOOL, w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int,
         ctypes.c_int, w.HWND, ctypes.c_void_p)  # fmt: skip
_declare(user32, "DestroyMenu", w.BOOL, w.HMENU)
_declare(user32, "SetForegroundWindow", w.BOOL, w.HWND)
_declare(user32, "GetCursorPos", w.BOOL, ctypes.POINTER(w.POINT))
_declare(user32, "MessageBoxW", ctypes.c_int, w.HWND, w.LPCWSTR, w.LPCWSTR, w.UINT)
_declare(user32, "GetLastActivePopup", w.HWND, w.HWND)
_declare(user32, "OpenClipboard", w.BOOL, w.HWND)
_declare(user32, "CloseClipboard", w.BOOL)
_declare(user32, "EmptyClipboard", w.BOOL)
_declare(user32, "GetClipboardData", w.HANDLE, w.UINT)
_declare(user32, "SetClipboardData", w.HANDLE, w.UINT, w.HANDLE)
_declare(user32, "RegisterClipboardFormatW", w.UINT, w.LPCWSTR)
_declare(user32, "GetDC", w.HDC, w.HWND)
_declare(user32, "ReleaseDC", ctypes.c_int, w.HWND, w.HDC)
_declare(user32, "BeginPaint", w.HDC, w.HWND, ctypes.c_void_p)
_declare(user32, "EndPaint", w.BOOL, w.HWND, ctypes.c_void_p)
_declare(user32, "GetClientRect", w.BOOL, w.HWND, ctypes.POINTER(w.RECT))
_declare(user32, "FillRect", ctypes.c_int, w.HDC, ctypes.POINTER(w.RECT), w.HBRUSH)
_declare(user32, "DrawTextW", ctypes.c_int, w.HDC, w.LPCWSTR, ctypes.c_int,
         ctypes.POINTER(w.RECT), w.UINT)  # fmt: skip
_declare(user32, "ShowWindow", w.BOOL, w.HWND, ctypes.c_int)
_declare(user32, "UpdateWindow", w.BOOL, w.HWND)
_declare(user32, "NotifyWinEvent", None, w.DWORD, w.HWND, w.LONG, w.LONG)
_declare(user32, "SystemParametersInfoW", w.BOOL, w.UINT, w.UINT, w.LPVOID, w.UINT)
_declare(gdi32, "CreateFontW", w.HFONT, *[ctypes.c_int] * 5, *[w.DWORD] * 8, w.LPCWSTR)
_declare(gdi32, "CreateSolidBrush", w.HBRUSH, w.COLORREF)
_declare(gdi32, "SelectObject", w.HGDIOBJ, w.HDC, w.HGDIOBJ)
_declare(gdi32, "DeleteObject", w.BOOL, w.HGDIOBJ)
_declare(gdi32, "SetBkMode", ctypes.c_int, w.HDC, ctypes.c_int)
_declare(gdi32, "SetTextColor", w.COLORREF, w.HDC, w.COLORREF)
_declare(shell32, "Shell_NotifyIconW", w.BOOL, w.DWORD, ctypes.POINTER(NOTIFYICONDATA))
_declare(shell32, "DragQueryFileW", w.UINT, w.HANDLE, w.UINT, w.LPWSTR, w.UINT)
_declare(kernel32, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)
_declare(kernel32, "GlobalAlloc", w.HGLOBAL, w.UINT, ctypes.c_size_t)
_declare(kernel32, "GlobalLock", ctypes.c_void_p, w.HGLOBAL)
_declare(kernel32, "GlobalUnlock", w.BOOL, w.HGLOBAL)
_declare(kernel32, "GlobalFree", w.HGLOBAL, w.HGLOBAL)
_declare(kernel32, "CreateMutexW", w.HANDLE, w.LPVOID, w.BOOL, w.LPCWSTR)

WM_DESTROY, WM_CLOSE, WM_COPYDATA = 0x2, 0x10, 0x4A
WM_COMMAND, WM_TIMER, WM_HOTKEY = 0x111, 0x113, 0x312
WM_LBUTTONUP, WM_CONTEXTMENU, NIN_SELECT, NIN_KEYSELECT = 0x202, 0x7B, 0x400, 0x401
WM_TRAY, WM_DONE = 0x8001, 0x8002  # WM_APP range: ours
CF_UNICODETEXT, CF_HDROP = 13, 15

# --- words ------------------------------------------------------------------------------

EN = {
    "on": "veilgate is on",
    "starting": "veilgate is starting…",
    "degraded": "veilgate is degraded: nothing is sent",
    "down": "veilgate is stopped: nothing is sent",
    "mask": "Mask the clipboard\tCtrl+Alt+M",
    "restore": "Restore the clipboard\tCtrl+Alt+R",
    "new": "Start a new conversation…",
    "folder": "Open my veilgate folder (dictionary, log)",
    "doctor": "Check the installation",
    "quit": "Quit veilgate",
    "masked": "{n} value(s) masked. Read it again before you send it, then paste.",
    "masked_none": "Nothing was recognized as personal data. Read it again before you send it.",
    "restored": "Real values are back. Paste the answer where you need it.",
    "restored_none": "No label to restore in this text.",
    "restored_some": "{n} label(s) belong to another conversation and were left as they are.",
    "empty": "The clipboard holds no text. Copy text, or one file, first.",
    "one_file": "Copy one file at a time.",
    "busy": "Another program is using the clipboard. Try again.",
    "new_ask": "Forget the names of the current conversation?\n\nAnswers you have not restored yet "
    "can no longer be restored.",
    "new_done": "New conversation: labels start again from 1.",
    "hotkey": "Another program already uses {keys}. Use the menu of this icon instead.",
    "file_masked": "{n} value(s) masked: {name}",
    "file_restored": "Real values are back: {name}",
    "wont_start": "The server does not start. Click “Check the installation”.",
}
FR = {
    "on": "veilgate est actif",
    "starting": "veilgate démarre…",
    "degraded": "veilgate est dégradé : rien n'est envoyé",
    "down": "veilgate est arrêté : rien n'est envoyé",
    "mask": "Masquer le presse-papiers\tCtrl+Alt+M",
    "restore": "Restaurer le presse-papiers\tCtrl+Alt+R",
    "new": "Commencer une nouvelle conversation…",
    "folder": "Ouvrir mon dossier veilgate (dictionnaire, journal)",
    "doctor": "Vérifier l'installation",
    "quit": "Quitter veilgate",
    "masked": "{n} valeur(s) masquée(s). Relisez avant d'envoyer, puis collez.",
    "masked_none": "Aucune donnée personnelle reconnue. Relisez avant d'envoyer.",
    "restored": "Les vraies valeurs sont revenues. Collez la réponse où vous voulez.",
    "restored_none": "Aucune étiquette à restaurer dans ce texte.",
    "restored_some": "{n} étiquette(s) d'une autre conversation, laissée(s) telle(s) quelle(s).",
    "empty": "Le presse-papiers ne contient pas de texte. Copiez d'abord un texte, ou un fichier.",
    "one_file": "Copiez un seul fichier à la fois.",
    "busy": "Un autre programme utilise le presse-papiers. Réessayez.",
    "new_ask": "Oublier les noms de la conversation en cours ?\n\nLes réponses pas encore "
    "restaurées ne pourront plus l'être.",
    "new_done": "Nouvelle conversation : les étiquettes repartent de 1.",
    "hotkey": "Un autre programme utilise déjà {keys}. Passez par le menu de cette icône.",
    "file_masked": "{n} valeur(s) masquée(s) : {name}",
    "file_restored": "Les vraies valeurs sont revenues : {name}",
    "wont_start": "Le serveur ne démarre pas. Cliquez sur « Vérifier l'installation ».",
}


def words() -> dict[str, str]:
    return FR if kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x0C else EN


# --- clipboard --------------------------------------------------------------------------


class ClipboardBusy(OSError):
    pass


@contextlib.contextmanager
def _clipboard(owner=None):
    for _ in range(20):  # another program may hold it for an instant
        if user32.OpenClipboard(owner):
            break
        time.sleep(0.05)
    else:
        raise ClipboardBusy("clipboard in use")
    try:
        yield
    finally:
        user32.CloseClipboard()


def read_clipboard() -> str:
    with _clipboard():
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)


def read_clipboard_files() -> list[Path]:
    """Files copied in Explorer."""
    with _clipboard():
        handle = user32.GetClipboardData(CF_HDROP)
        if not handle:
            return []
        out = []
        for i in range(shell32.DragQueryFileW(handle, 0xFFFFFFFF, None, 0)):
            size = shell32.DragQueryFileW(handle, i, None, 0) + 1
            buffer = ctypes.create_unicode_buffer(size)
            shell32.DragQueryFileW(handle, i, buffer, size)
            out.append(Path(buffer.value))
        return out


def _put(fmt: int, data: bytes) -> None:
    handle = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
    if not handle:
        raise MemoryError
    ctypes.memmove(kernel32.GlobalLock(handle), data, len(data))
    kernel32.GlobalUnlock(handle)
    if not user32.SetClipboardData(fmt, handle):  # on success Windows owns the memory
        kernel32.GlobalFree(handle)
        raise ClipboardBusy("clipboard refused the text")


def write_clipboard(text: str, private: bool = False) -> None:
    """`private`: real values, kept out of the clipboard history and of its cloud copy."""
    text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    owner = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
    try:
        with _clipboard(owner):
            user32.EmptyClipboard()
            _put(CF_UNICODETEXT, (text + "\0").encode("utf-16-le", "surrogatepass"))
            if private:
                for name in ("CanIncludeInClipboardHistory", "CanUploadToCloudClipboard"):
                    _put(user32.RegisterClipboardFormatW(name), bytes(4))
    finally:
        user32.DestroyWindow(owner)


# --- messages ---------------------------------------------------------------------------


def find():
    """The running icon's window, or None."""
    return user32.FindWindowW(CLASS_NAME, None) or None


def _icon(name: str):
    path = str(resources.files("veilgate").joinpath(f"data/{name}.ico"))
    return user32.LoadImageW(None, path, 1, 0, 0, 0x10 | 0x40)  # icon, from file, default size


def _data(hwnd) -> NOTIFYICONDATA:
    data = NOTIFYICONDATA()
    data.cbSize, data.hWnd, data.uID = ctypes.sizeof(data), hwnd, 1
    return data


class Popup:
    """A small window above the clock, for a few seconds. Not a Windows notification: with
    "Do not disturb" on, Windows drops those without a trace, and "read it again before you
    send it" must be seen. It never takes the keyboard; a click closes it."""

    SECONDS = 6
    WIDTH, PAD = 360, 16

    def __init__(self, message: str) -> None:
        self.message = message
        self.proc = PROC(self.handle)  # kept: Windows calls it for the window's whole life
        instance = kernel32.GetModuleHandleW(None)
        name = f"VeilgatePopup{id(self)}"
        cls = WNDCLASS(lpfnWndProc=self.proc, hInstance=instance, lpszClassName=name)
        user32.RegisterClassW(ctypes.byref(cls))
        self.scale = (user32.GetDpiForSystem() or 96) / 96
        self.bold, self.plain = self.font(600), self.font(400)
        area = w.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)  # the screen, less the bar
        width = self.px(self.WIDTH)
        height = self.text_height(width) + self.px(3 * self.PAD + 8)
        gap = self.px(12)
        # On top, no taskbar button, never active.
        self.hwnd = user32.CreateWindowExW(
            0x8 | 0x80 | 0x08000000, name, message, 0x80000000,
            area.right - width - gap, area.bottom - height - gap, width, height,
            None, None, instance, None,
        )  # fmt: skip
        user32.ShowWindow(self.hwnd, 4)  # shown, not activated
        user32.UpdateWindow(self.hwnd)
        user32.NotifyWinEvent(0x2, self.hwnd, 0, 0)  # an alert: screen readers read the title
        user32.SetTimer(self.hwnd, 1, self.SECONDS * 1000, None)

    def px(self, n: float) -> int:
        return round(n * self.scale)

    def font(self, weight: int):
        return gdi32.CreateFontW(-self.px(14), 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")

    def text_height(self, width: int) -> int:
        dc = user32.GetDC(None)
        old = gdi32.SelectObject(dc, self.plain)
        box = w.RECT(0, 0, width - self.px(2 * self.PAD), 0)
        user32.DrawTextW(dc, self.message, -1, ctypes.byref(box), 0x10 | 0x400 | 0x800)  # measure
        gdi32.SelectObject(dc, old)
        user32.ReleaseDC(None, dc)
        return box.bottom

    def paint(self, hwnd) -> None:
        state = ctypes.create_string_buffer(128)  # PAINTSTRUCT
        dc = user32.BeginPaint(hwnd, state)
        box = w.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(box))
        for color, right in ((0x2D2D2D, box.right), (0xBF5F1F, self.px(5))):  # BGR
            brush = gdi32.CreateSolidBrush(color)
            user32.FillRect(dc, ctypes.byref(w.RECT(0, 0, right, box.bottom)), brush)
            gdi32.DeleteObject(brush)
        gdi32.SetBkMode(dc, 1)
        gdi32.SetTextColor(dc, 0xFFFFFF)
        pad, title = self.px(self.PAD), self.px(self.PAD + 8)
        old = gdi32.SelectObject(dc, self.bold)
        top = w.RECT(pad, pad // 2, box.right - pad, pad // 2 + title)
        user32.DrawTextW(dc, "veilgate", -1, ctypes.byref(top), 0x800)
        gdi32.SelectObject(dc, self.plain)
        body = w.RECT(pad, pad + title, box.right - pad, box.bottom)
        user32.DrawTextW(dc, self.message, -1, ctypes.byref(body), 0x10 | 0x800)  # wrapped
        gdi32.SelectObject(dc, old)
        user32.EndPaint(hwnd, state)

    def handle(self, hwnd, message, wparam, lparam):
        if message == 0xF:  # WM_PAINT
            self.paint(hwnd)
        elif message in (WM_TIMER, WM_LBUTTONUP):
            self.close()
        else:
            return user32.DefWindowProcW(hwnd, message, wparam, lparam)
        return 0

    def close(self) -> None:
        if self.hwnd:
            hwnd, self.hwnd = self.hwnd, None
            user32.DestroyWindow(hwnd)
            gdi32.DeleteObject(self.bold)
            gdi32.DeleteObject(self.plain)


def notify(message: str) -> None:
    """Show a message: through the running icon, or by ourselves for a few seconds."""
    hwnd = find()
    if hwnd:
        raw = ctypes.create_unicode_buffer(message[:1000])
        copy = COPYDATA(1, ctypes.sizeof(raw), ctypes.cast(raw, ctypes.c_void_p))
        done = ctypes.c_size_t()
        if user32.SendMessageTimeoutW(
            hwnd, WM_COPYDATA, 0, ctypes.addressof(copy), 0x2, 2000, ctypes.byref(done)
        ):
            return
    popup = Popup(message)
    message_in = w.MSG()
    until = time.monotonic() + Popup.SECONDS + 1
    while popup.hwnd and time.monotonic() < until:
        while user32.PeekMessageW(ctypes.byref(message_in), None, 0, 0, 1):
            user32.DispatchMessageW(ctypes.byref(message_in))
        time.sleep(0.05)
    popup.close()


# --- actions ----------------------------------------------------------------------------


def mask_clipboard(url: str, session: str, say: dict[str, str]) -> str:
    """Mask the clipboard in place. Returns the sentence to show."""
    copied = read_clipboard_files()
    if len(copied) > 1:
        return say["one_file"]
    if copied:
        from . import files

        text = files.read(copied[0]).text
    else:
        text = read_clipboard()
    if not text.strip():
        return say["empty"]
    masked = local.call(url, "/veil/mask", session, [text])["texts"][0]
    write_clipboard(masked)
    n = local.labels(masked)
    return say["masked"].format(n=n) if n else say["masked_none"]


def restore_clipboard(url: str, session: str, say: dict[str, str]) -> str:
    text = read_clipboard()
    if not text.strip():
        return say["empty"]
    if not local.labels(text):
        return say["restored_none"]
    restored = local.call(url, "/veil/unmask", session, [text])["texts"][0]
    write_clipboard(restored, private=True)
    left = local.labels(restored)
    return say["restored_some"].format(n=left) if left else say["restored"]


# --- the icon ---------------------------------------------------------------------------

HOTKEYS = {1: ("mask", ord("M"), "Ctrl+Alt+M"), 2: ("restore", ord("R"), "Ctrl+Alt+R")}
MENU = ["mask", "restore", "new", None, "folder", "doctor", None, "quit"]
CHECK_MS = 5000


class Tray:
    def __init__(self) -> None:
        loaded = load()
        self.url, self.session = loaded["url"], loaded["session"]
        self.say = words()
        self.state = "starting"
        self.shown = self.in_menu = self.asking = False
        self.popup: Popup | None = None
        self.busy = threading.Lock()
        self.checking = threading.Lock()
        self.results: deque[tuple[str, str]] = deque()
        self.server: subprocess.Popen | None = None
        self.failures, self.retry_at = 0, 0.0
        self.closing = False
        self.icons = {"on": _icon("veilgate"), "off": _icon("veilgate-off")}
        self.taskbar = user32.RegisterWindowMessageW("TaskbarCreated")
        self.proc = PROC(self.handle)  # kept: Windows calls it for the window's whole life
        instance = kernel32.GetModuleHandleW(None)
        cls = WNDCLASS(lpfnWndProc=self.proc, hInstance=instance, lpszClassName=CLASS_NAME)
        user32.RegisterClassW(ctypes.byref(cls))
        self.hwnd = user32.CreateWindowExW(
            0, CLASS_NAME, "veilgate", 0, 0, 0, 0, 0, None, None, instance, None
        )
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())

    def run(self) -> None:
        self.draw()
        for number, (_, key, name) in HOTKEYS.items():
            # Ctrl, Alt, no repeat while held down
            if not user32.RegisterHotKey(self.hwnd, number, 0x4000 | 0x2 | 0x1, key):
                self.tell(self.say["hotkey"].format(keys=name))
        user32.SetTimer(self.hwnd, 1, CHECK_MS, None)
        self.background(self.check)
        message = w.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(message))

    # --- drawing (window thread only)

    def draw(self) -> None:
        data = _data(self.hwnd)
        data.uFlags = 0x1 | 0x2 | 0x4 | 0x80  # message, icon, tip, tip shown
        data.uCallbackMessage = WM_TRAY
        data.hIcon = self.icons["on" if self.state == "on" else "off"]
        data.szTip = self.say[self.state][:127]
        if self.shown and shell32.Shell_NotifyIconW(1, ctypes.byref(data)):
            return
        # Before Explorer is ready at login this fails; the timer tries again.
        self.shown = bool(shell32.Shell_NotifyIconW(0, ctypes.byref(data)))
        data.uVersion = 4  # only then may the menu take the keyboard when opened with Enter
        shell32.Shell_NotifyIconW(4, ctypes.byref(data))

    def pop_up(self, message: str) -> None:
        if self.popup:
            self.popup.close()
        self.popup = Popup(message)

    def menu(self) -> None:
        if self.asking:  # a question waits for its answer: show it, never ask twice
            user32.SetForegroundWindow(user32.GetLastActivePopup(self.hwnd))
            return
        if self.in_menu:  # Enter is reported twice
            return
        self.in_menu = True
        try:
            self.open_menu()
        finally:
            self.in_menu = False

    def open_menu(self) -> None:
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, 0x2, 0, self.say[self.state])  # disabled: a title
        user32.AppendMenuW(menu, 0x800, 0, None)
        for i, name in enumerate(MENU, 1):
            user32.AppendMenuW(menu, 0 if name else 0x800, i, self.say[name] if name else None)
        point = w.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        user32.SetForegroundWindow(self.hwnd)  # so that a click elsewhere closes the menu
        user32.TrackPopupMenu(menu, 0x2, point.x, point.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, 0, 0, 0)
        user32.DestroyMenu(menu)

    def handle(self, hwnd, message, wparam, lparam):
        try:
            if message == WM_TRAY and lparam & 0xFFFF in (
                WM_CONTEXTMENU,
                NIN_SELECT,
                NIN_KEYSELECT,
            ):
                self.menu()
            elif message == WM_HOTKEY:
                self.act(HOTKEYS[wparam][0])
            elif message == WM_COMMAND:
                self.act(MENU[(wparam & 0xFFFF) - 1])
            elif message == WM_TIMER:
                self.background(self.check)
            elif message == WM_DONE:
                self.show_results()
            elif message == WM_COPYDATA:
                copy = ctypes.cast(lparam, ctypes.POINTER(COPYDATA)).contents
                text = ctypes.string_at(copy.lpData, min(copy.cbData, 2048)).decode("utf-16-le")
                self.pop_up(text.split("\0")[0])
                return 1
            elif message == self.taskbar:  # Explorer restarted: the icon is gone
                self.shown = False
                self.draw()
            elif message == WM_CLOSE:
                self.closing = True
                user32.DestroyWindow(hwnd)
            elif message == WM_DESTROY:
                shell32.Shell_NotifyIconW(2, ctypes.byref(_data(hwnd)))
                user32.PostQuitMessage(0)
            else:
                return user32.DefWindowProcW(hwnd, message, wparam, lparam)
        except Exception as exc:  # noqa: BLE001 - one failed action must not end the icon
            self.tell(f"veilgate: {exc.__class__.__name__}")
        return 0

    def show_results(self) -> None:
        while self.results:
            kind, value = self.results.popleft()
            if kind == "state":
                self.state = value
                self.draw()
            else:
                self.pop_up(value)

    # --- work (other threads: they only post)

    def post(self, kind: str, value: str) -> None:
        self.results.append((kind, value))
        user32.PostMessageW(self.hwnd, WM_DONE, 0, 0)

    def tell(self, message: str) -> None:
        self.post("say", message)

    def background(self, work) -> None:
        threading.Thread(target=work, daemon=True).start()

    def ask(self, question: str) -> bool:
        """Yes or No, "No" by default: a forgotten table cannot be rebuilt."""
        if self.asking:
            return False
        self.asking = True
        try:
            # question mark, second button the default, brought to the front
            flags = 0x4 | 0x20 | 0x100 | 0x10000
            return user32.MessageBoxW(self.hwnd, question, "veilgate", flags) == 6
        finally:
            self.asking = False

    def act(self, name: str | None) -> None:
        if name == "quit":
            self.closing = True
            self.background(self.quit)
        elif name == "new":
            if self.ask(self.say["new_ask"]):
                self.background(lambda: self.work("new"))
        elif name:
            self.background(lambda: self.work(name))

    def work(self, name: str) -> None:
        from .files import Unreadable

        if not self.busy.acquire(blocking=False):
            return
        try:
            if name == "mask":
                self.tell(mask_clipboard(self.url, self.session, self.say))
            elif name == "restore":
                self.tell(restore_clipboard(self.url, self.session, self.say))
            elif name == "new":
                local.forget(self.url, self.session)
                self.tell(self.say["new_done"])
            elif name == "folder":
                subprocess.Popen(["explorer.exe", str(user_config_dir())])
            elif name == "doctor":
                report, _ = local.doctor_report()
                target = user_config_dir() / "diagnostic.txt"
                target.write_text(report, encoding="utf-8-sig")
                subprocess.Popen(["notepad.exe", str(target)])
        except ClipboardBusy:
            self.tell(self.say["busy"])
        except (local.ServerError, Unreadable) as exc:
            self.tell(str(exc))
        except Exception as exc:  # noqa: BLE001 - say it; never the values
            self.tell(f"veilgate: {exc.__class__.__name__}")
        finally:
            self.busy.release()

    def quit(self) -> None:
        from .__main__ import stop_server

        stop_server(self.url)
        user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    def check(self) -> None:
        """Look at the server and start it when nothing answers."""
        if not self.checking.acquire(blocking=False):
            return
        try:
            report = local.health(self.url)
            if report is not None:
                self.failures = 0
                state = "on" if report["status"] == "ok" else "degraded"
            elif self.closing or not local.is_local(self.url):
                state = "down"
            elif self.server is not None and self.server.poll() is None:
                state = "starting"
            elif time.monotonic() < self.retry_at:
                state = "down"
            else:
                if self.server is not None:  # the last one we started is gone
                    self.failures += 1
                    self.retry_at = time.monotonic() + min(300, 10 * 2**self.failures)
                    if self.failures == 2:
                        self.tell(self.say["wont_start"])
                self.server = local.spawn(["serve"])
                state = "starting"
            if state != self.state or not self.shown:
                self.post("state", state)
        finally:
            self.checking.release()


def close() -> None:
    """End the running icon, which would start the server again (`veilgate stop`)."""
    hwnd = find()
    if not hwnd:
        return
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    for _ in range(50):
        if not find():
            return
        time.sleep(0.1)


def main() -> None:
    mutex = kernel32.CreateMutexW(None, False, "Local\\VeilgateTray")
    if not mutex or ctypes.get_last_error() == 183 or find():  # one icon per session
        return
    Tray().run()
