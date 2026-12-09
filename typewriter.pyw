# -*- coding: utf-8 -*-
"""逐字打字机（Windows 桌面版）

把粘贴进来的文本当成"键盘输入"，一个字一个字地敲进**当前聚焦**的窗口/输入框里。

原理：
  * 界面用 Python 标准库 tkinter
  * 注入用 Win32 SendInput + KEYEVENTF_UNICODE：直接把 Unicode 字符塞进目标窗口，
    不经过输入法、不需要切换键盘布局，中文/emoji 都能打
  * 热键用 GetAsyncKeyState 轮询：F9 开始、F10 停止，窗口在后台也生效

依赖：仅 Python 3.8+ 标准库，无需安装任何第三方包。
"""

from __future__ import annotations

import ctypes
import math
import os
import queue
import random
import sys
import tempfile
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from ctypes import wintypes
from tkinter import messagebox, ttk

APP_TITLE = "逐字打字机"
APP_VERSION = "1.0"

# ---------------------------------------------------------------- Win32 基础

user32 = ctypes.WinDLL("user32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_TAB = 0x09
VK_RETURN = 0x0D
VK_F9 = 0x78
VK_F10 = 0x79

user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.GetAsyncKeyState.argtypes = (wintypes.INT,)
user32.GetAsyncKeyState.restype = wintypes.SHORT
user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
user32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
user32.FindWindowW.restype = wintypes.HWND
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.AttachThreadInput.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
user32.SetWindowPos.argtypes = (
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
)


class FLASHWINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("hwnd", wintypes.HWND),
        ("dwFlags", wintypes.DWORD),
        ("uCount", wintypes.UINT),
        ("dwTimeout", wintypes.DWORD),
    ]


user32.FlashWindowEx.argtypes = (ctypes.POINTER(FLASHWINFO),)
user32.FlashWindowEx.restype = wintypes.BOOL

SW_SHOWNOACTIVATE = 4
SW_RESTORE = 9
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
FLASHW_ALL = 0x0003
FLASHW_TIMERNOFG = 0x000C

WINDOW_TITLE = f"{APP_TITLE} v{APP_VERSION}"
MUTEX_NAME = "Local\\TypeWriter_SingleInstance_5C1E7A90"
ERROR_ALREADY_EXISTS = 183

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

_MUTEX_KEEPALIVE = None  # 句柄要在进程存活期间一直持有


def _single_instance_guard():
    """返回 (mutex, 是否已有实例在跑)。第二个实例会被拒之门外。"""
    global _MUTEX_KEEPALIVE
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    already = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    _MUTEX_KEEPALIVE = handle
    return handle, already


def _activate_existing_window() -> bool:
    """把已经在跑的那个窗口拉到前台（典型的前台锁处理）。"""
    hwnd = user32.FindWindowW(None, WINDOW_TITLE)
    if not hwnd:
        return False
    user32.ShowWindow(hwnd, SW_RESTORE)
    fg = user32.GetForegroundWindow()
    tid_fg = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    tid_me = kernel32.GetCurrentThreadId()
    if tid_fg and tid_fg != tid_me:
        user32.AttachThreadInput(tid_me, tid_fg, True)
        user32.SetForegroundWindow(hwnd)
        user32.AttachThreadInput(tid_me, tid_fg, False)
    else:
        user32.SetForegroundWindow(hwnd)
    return True


def _unit_input(unit: int, keyup: bool) -> "INPUT":
    """一个 UTF-16 码元的按下/抬起事件。"""
    flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if keyup else 0)
    return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(0, unit, flags, 0, 0)))


def _vk_input(vk: int, keyup: bool) -> "INPUT":
    """一个虚拟键（回车/制表符）的按下/抬起事件。"""
    scan = user32.MapVirtualKeyW(vk, 0)
    flags = KEYEVENTF_KEYUP if keyup else 0
    return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(vk, scan, flags, 0, 0)))


def _send(inputs) -> int:
    n = len(inputs)
    arr = (INPUT * n)(*inputs)
    return user32.SendInput(n, arr, ctypes.sizeof(INPUT))


def _utf16_units(ch: str):
    """把一个字符拆成 UTF-16 码元（emoji 会拆成两个）。"""
    raw = ch.encode("utf-16-le", "surrogatepass")
    return [raw[i] | (raw[i + 1] << 8) for i in range(0, len(raw), 2)]


# ---------------------------------------------------------------- 打字引擎


class Typist:
    """把字符串逐字敲出去；stop_event 置位则立刻停下。"""

    def __init__(self, stop_event: threading.Event):
        self.stop_event = stop_event

    def _sleep(self, seconds: float) -> bool:
        end = time.perf_counter() + max(0.0, seconds)
        while True:
            if self.stop_event.is_set():
                return False
            left = end - time.perf_counter()
            if left <= 0:
                return True
            time.sleep(min(0.01, left))

    def run(self, text, interval_ms, jitter, trailing_enter=False, on_progress=None) -> bool:
        """返回 True 表示完整打完，False 表示被中途停止。"""
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        total = len(text)
        done = 0

        for ch in text:
            if self.stop_event.is_set():
                return False
            if ch == "\n":
                sent = _send([_vk_input(VK_RETURN, False), _vk_input(VK_RETURN, True)])
            elif ch == "\t":
                sent = _send([_vk_input(VK_TAB, False), _vk_input(VK_TAB, True)])
            else:
                sent = 0
                for unit in _utf16_units(ch):
                    sent = _send([_unit_input(unit, False), _unit_input(unit, True)])

            # 第一个字符就注入失败：多半是目标程序以管理员权限运行，被 UIPI 拦了
            if done == 0 and sent == 0:
                raise RuntimeError(
                    "系统拒绝了按键注入。目标程序可能以管理员权限运行，"
                    "请关闭本程序，右键选择“以管理员身份运行”后再试。"
                )

            done += 1
            if on_progress is not None:
                on_progress(done, total)

            delay = interval_ms / 1000.0
            if jitter > 0:
                delay *= 1.0 + random.uniform(-jitter, jitter)
            if not self._sleep(delay):
                return False

        if trailing_enter and not self.stop_event.is_set():
            _send([_vk_input(VK_RETURN, False), _vk_input(VK_RETURN, True)])

        return True


# ---------------------------------------------------------------- 界面

PLACEHOLDER = "点一下这里，再粘贴要打的文本（Ctrl+V）……"

COLORS = {
    "idle": "#4b5563",
    "busy": "#1a6fd1",
    "ok": "#1a7f37",
    "warn": "#b45309",
    "err": "#b91c1c",
    "hint": "#9aa0a6",
}


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.state = "idle"  # idle / countdown / typing / done
        self.stop_event = threading.Event()
        self.ui_queue: "queue.Queue[tuple]" = queue.Queue()
        self._done = 0
        self._total = 0
        self._deadline = 0.0
        self._shutdown = False
        self._placeholder_active = False
        self._target_text = ""
        self._minimized_by_us = False

        self._setup_style()
        self._build_ui()
        self._install_placeholder()
        self._start_hotkey_thread()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<F9>", lambda e: self.start())
        self.root.bind("<F10>", lambda e: self.stop())
        self.root.after(60, self._tick)

    # -- 外观 ------------------------------------------------------------

    def _setup_style(self):
        families = set(tkfont.families(self.root))
        for name in ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"):
            if name in families:
                self.ui_font = name
                break
        else:
            self.ui_font = "TkDefaultFont"

        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure(".", font=(self.ui_font, 10))
        style.configure("TButton", padding=(12, 6))
        style.configure("Big.TButton", font=(self.ui_font, 11, "bold"), padding=(18, 9))
        style.configure("Stop.TButton", padding=(12, 6))
        style.configure("TLabelframe.Label", font=(self.ui_font, 10, "bold"))

    # -- 布局 ------------------------------------------------------------

    def _build_ui(self):
        # 注意：进程是 DPI 感知的，字体按点缩放（150% 下自动放大），所以窗口尺寸
        # 必须由布局的自然尺寸决定，不能写死像素高度，否则高 DPI 下会被裁掉。
        scale = max(1.0, self.root.winfo_fpixels("1i") / 96.0)

        outer = ttk.Frame(self.root, padding=(14, 12, 14, 10))
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        # 1) 文本区
        head = ttk.Frame(outer)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(head, text="① 粘贴要打的文本").pack(side="left")
        self.lbl_count = ttk.Label(head, text="0 字", foreground=COLORS["hint"])
        self.lbl_count.pack(side="right")
        # 置顶开关（贴着标题栏那排按钮下方的右侧）
        self.var_topmost = tk.BooleanVar(value=False)
        self.chk_topmost = ttk.Checkbutton(
            head,
            text="📌 置顶",
            style="Toolbutton",
            variable=self.var_topmost,
            command=self._apply_topmost,
        )
        self.chk_topmost.pack(side="right", padx=(0, 10))

        box = ttk.Frame(outer)
        box.grid(row=1, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)

        self.text = tk.Text(
            box,
            wrap="word",
            undo=True,
            relief="solid",
            borderwidth=1,
            highlightthickness=0,
            font=(self.ui_font, 11),
            padx=8,
            pady=6,
            spacing1=1,
            spacing3=1,
            height=13,
            width=46,
        )
        self.text.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(box, orient="vertical", command=self.text.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=sb.set)

        for seq in ("<KeyPress>", "<<Paste>>", "<Button-1>", "<<Cut>>"):
            self.text.bind(seq, self._on_text_activity)
        self.text.bind("<Button-3>", self._popup_menu)

        # 2) 参数
        opts = ttk.LabelFrame(outer, text="② 打字参数", padding=(12, 8))
        opts.grid(row=2, column=0, sticky="ew", pady=(10, 8))
        opts.columnconfigure(1, weight=1)

        self.var_interval = tk.IntVar(value=45)
        self.var_countdown = tk.IntVar(value=3)
        self.var_jitter = tk.BooleanVar(value=True)
        self.var_minimize = tk.BooleanVar(value=True)
        self.var_restore = tk.BooleanVar(value=True)
        self.var_trailing = tk.BooleanVar(value=False)

        row1 = ttk.Frame(opts)
        row1.grid(row=0, column=0, columnspan=3, sticky="ew")
        ttk.Label(row1, text="每字间隔").pack(side="left")
        ttk.Spinbox(
            row1, from_=5, to=500, increment=5, width=5, textvariable=self.var_interval
        ).pack(side="left", padx=(6, 2))
        ttk.Label(row1, text="毫秒").pack(side="left")
        ttk.Label(row1, text="（20–60 比较像真人，太快个别网页会丢字）", foreground=COLORS["hint"]).pack(
            side="left", padx=(8, 0)
        )

        row2 = ttk.Frame(opts)
        row2.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        ttk.Checkbutton(row2, text="随机抖动 ±35%（更自然）", variable=self.var_jitter).pack(side="left")
        ttk.Label(row2, text="开始倒计时").pack(side="left", padx=(18, 0))
        ttk.Spinbox(
            row2, from_=1, to=15, width=4, textvariable=self.var_countdown
        ).pack(side="left", padx=(6, 2))
        ttk.Label(row2, text="秒").pack(side="left")

        row3 = ttk.Frame(opts)
        row3.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        ttk.Checkbutton(row3, text="开始后最小化本窗口", variable=self.var_minimize).pack(side="left")
        ttk.Checkbutton(row3, text="打完后自动恢复窗口", variable=self.var_restore).pack(
            side="left", padx=(16, 0)
        )
        ttk.Checkbutton(row3, text="末尾自动回车", variable=self.var_trailing).pack(
            side="left", padx=(16, 0)
        )

        # 3) 操作
        actions = ttk.Frame(outer)
        actions.grid(row=3, column=0, sticky="ew")
        self.btn_start = ttk.Button(
            actions, text="▶  开始打字  (F9)", style="Big.TButton", command=self.start
        )
        self.btn_start.pack(side="left")
        self.btn_stop = ttk.Button(
            actions, text="■  停止  (F10)", style="Stop.TButton", command=self.stop
        )
        self.btn_stop.pack(side="left", padx=(10, 0))
        self.btn_stop.state(["disabled"])
        self.btn_clear = ttk.Button(actions, text="清空", command=self.clear_text)
        self.btn_clear.pack(side="right")

        # 4) 状态
        status = ttk.Frame(outer)
        status.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        status.columnconfigure(0, weight=1)
        self.lbl_status = tk.Label(
            status,
            text="就绪：粘贴文本后按 F9 开始",
            anchor="w",
            fg=COLORS["idle"],
            font=(self.ui_font, 10),
        )
        self.lbl_status.grid(row=0, column=0, sticky="ew")
        self.lbl_progress = ttk.Label(status, text="0 / 0", foreground=COLORS["hint"])
        self.lbl_progress.grid(row=0, column=1, sticky="e")

        self.progress = ttk.Progressbar(outer, mode="determinate", maximum=1, value=0)
        self.progress.grid(row=5, column=0, sticky="ew", pady=(6, 0))

        ttk.Label(
            outer,
            text="用法：粘贴文本 → 按 F9 → 倒计时内点进目标输入框 → 自动逐字输入；F10 随时停止。",
            foreground=COLORS["hint"],
            font=(self.ui_font, 9),
        ).grid(row=6, column=0, sticky="w", pady=(8, 0))

        # 按自然尺寸定窗口大小，再居中；这样任何 DPI 缩放下都不会裁掉控件
        self.root.update_idletasks()
        nat_w = self.root.winfo_reqwidth()
        nat_h = self.root.winfo_reqheight()
        win_w = max(nat_w, int(640 * scale))
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        win_h = min(nat_h, sh - int(80 * scale))
        x = max(0, (sw - win_w) // 2)
        y = max(0, (sh - win_h) // 3)
        self.root.geometry(f"{win_w}x{win_h}+{x}+{y}")
        self.root.minsize(int(win_w * 0.8), int(win_h * 0.72))

    # -- 占位提示 --------------------------------------------------------

    def _install_placeholder(self):
        self.text.insert("1.0", PLACEHOLDER)
        self.text.tag_add("placeholder", "1.0", "end")
        self.text.tag_config("placeholder", foreground=COLORS["hint"])
        self._placeholder_active = True

    def _on_text_activity(self, event=None):
        if self._placeholder_active:
            self._placeholder_active = False
            self.text.delete("1.0", "end")
            self.text.tag_remove("placeholder", "1.0", "end")

    def get_text(self) -> str:
        if self._placeholder_active:
            return ""
        return self.text.get("1.0", "end-1c")

    def clear_text(self):
        if self.state in ("typing", "countdown"):
            return
        self.text.delete("1.0", "end")
        self._placeholder_active = False
        self._install_placeholder()
        self.set_status("已清空", "idle")
        self.progress["value"] = 0
        self.lbl_progress.configure(text="0 / 0")

    def _popup_menu(self, event):
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="粘贴", command=lambda: self.text.event_generate("<<Paste>>"))
        menu.add_command(label="全选", command=lambda: self.text.tag_add("sel", "1.0", "end"))
        menu.add_separator()
        menu.add_command(label="清空", command=self.clear_text)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    # -- 启动 / 停止 -----------------------------------------------------

    def set_status(self, msg: str, kind: str = "idle"):
        self.lbl_status.configure(text=msg, fg=COLORS.get(kind, COLORS["idle"]))

    def _set_running_ui(self, running: bool):
        self.btn_start.state(["disabled"] if running else ["!disabled"])
        self.btn_stop.state(["!disabled"] if running else ["disabled"])
        self.btn_clear.state(["disabled"] if running else ["!disabled"])

    def start(self):
        if self.state in ("countdown", "typing"):
            return

        text = self.get_text().replace("\r\n", "\n").replace("\r", "\n")
        if not text.strip():
            self.set_status("文本是空的，先粘贴一段文字", "warn")
            messagebox.showinfo(APP_TITLE, "文本框里还没有内容。\n先把要打的文字粘贴进来，再按 F9 开始。")
            return

        self._target_text = text
        self._total = len(text)
        self._done = 0
        self.stop_event.clear()
        self.progress.configure(maximum=max(1, self._total), value=0)
        self.lbl_progress.configure(text=f"0 / {self._total}")

        self.state = "countdown"
        self._set_running_ui(True)

        seconds = max(1, int(self.var_countdown.get() or 3))
        self._deadline = time.monotonic() + seconds

        if self.var_minimize.get():
            self.root.iconify()
            self._minimized_by_us = True
        else:
            self._minimized_by_us = False

        self._countdown_tick()

    def _countdown_tick(self):
        if self.state != "countdown":
            return
        left = self._deadline - time.monotonic()
        if left <= 0:
            self._begin_typing()
            return
        self.set_status(f"{math.ceil(left)} 秒后开始 —— 请把光标点进目标输入框", "busy")
        self.root.after(80, self._countdown_tick)

    def _begin_typing(self):
        self.state = "typing"
        self.set_status("正在逐字输入……（F10 停止）", "busy")
        # 所有参数都在主线程取好再交给子线程，绝不让子线程碰 tkinter
        text = self._target_text
        interval = max(1, int(self.var_interval.get() or 45))
        jitter = 0.35 if self.var_jitter.get() else 0.0
        trailing = bool(self.var_trailing.get())
        threading.Thread(
            target=self._worker, args=(text, interval, jitter, trailing), daemon=True
        ).start()

    def _worker(self, text, interval, jitter, trailing):
        typist = Typist(self.stop_event)

        def on_progress(done, total):
            self._done = done

        try:
            finished = typist.run(
                text,
                interval_ms=interval,
                jitter=jitter,
                trailing_enter=trailing,
                on_progress=on_progress,
            )
        except Exception as exc:  # pragma: no cover - 防御性
            self.ui_queue.put(("error", str(exc)))
            return

        self.ui_queue.put(("done" if finished else "stopped", self._done))

    def stop(self):
        if self.state == "countdown":
            self.state = "idle"
            self.stop_event.set()
            self._set_running_ui(False)
            self.set_status("已取消", "warn")
        elif self.state == "typing":
            self.stop_event.set()
            self.set_status("正在停止……", "warn")

    def _on_close(self):
        self._shutdown = True
        self.stop_event.set()
        self.root.destroy()

    # -- 热键轮询 --------------------------------------------------------

    def _start_hotkey_thread(self):
        threading.Thread(target=self._hotkey_loop, daemon=True).start()

    def _hotkey_loop(self):
        """轮询 F9/F10。

        用低字节的"自上次调用以来按下过"位来兜底：极快的点按（按下即抬起）
        在高位已归零时仍能被捕获，不会漏。
        """
        keys = (VK_F9, VK_F10)
        prev_down = {vk: False for vk in keys}
        last_fire = {vk: 0.0 for vk in keys}
        while not self._shutdown:
            now = time.monotonic()
            for vk in keys:
                state = user32.GetAsyncKeyState(vk)
                down = bool(state & 0x8000)
                pressed_edge = bool(state & 0x0001)
                if (down and not prev_down[vk]) or pressed_edge:
                    if now - last_fire[vk] > 0.25:
                        last_fire[vk] = now
                        self.ui_queue.put(("hotkey", vk))
                prev_down[vk] = down
            time.sleep(0.02)

    # -- 主循环轮询 ------------------------------------------------------

    def _tick(self):
        while True:
            try:
                kind, payload = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "hotkey":
                if payload == VK_F9:
                    self.start()
                else:
                    self.stop()
            elif kind == "done":
                self.state = "done"
                self._set_running_ui(False)
                self.set_status(f"✅ 打完了，共 {self._total} 字", "ok")
                self.progress["value"] = self._total
                self._restore_window()
            elif kind == "stopped":
                self.state = "idle"
                self._set_running_ui(False)
                self.set_status(f"已停止（打到 {payload} / {self._total} 字）", "warn")
                self._restore_window()
            elif kind == "error":
                self.state = "idle"
                self._set_running_ui(False)
                self.set_status(f"出错：{payload}", "err")
                self._restore_window()

        # 状态刷新
        if self.state == "typing":
            self.progress["value"] = self._done
            self.lbl_progress.configure(text=f"{self._done} / {self._total}")
            self.set_status(f"正在逐字输入 {self._done} / {self._total} ……（F10 停止）", "busy")
        elif self.state in ("idle", "done"):
            n = len(self.get_text())
            self.lbl_count.configure(text=f"{n} 字")

        self.root.after(80, self._tick)

    def _restore_window(self):
        """打完后把窗口显示并提到最前，但不抢键盘焦点；同时闪任务栏。

        只有勾了"打完后自动恢复窗口"才会显示/置前；无论如何都会闪一下任务栏，
        好让你知道打完了。
        """
        try:
            hwnd = int(self.root.wm_frame(), 16)
        except (tk.TclError, ValueError):
            return
        try:
            if self.var_restore.get():
                if self._minimized_by_us or self.root.state() == "iconic":
                    user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                    self._minimized_by_us = False
                    try:
                        self.root.update_idletasks()
                    except tk.TclError:
                        pass
                    if self.root.state() == "iconic":
                        # 兜底：让 Tk 自己的状态跟上（这一步会激活窗口）
                        self.root.deiconify()
                # 提到最前，但不激活
                user32.SetWindowPos(
                    hwnd,
                    0,
                    0,
                    0,
                    0,
                    0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
                )
            info = FLASHWINFO(
                ctypes.sizeof(FLASHWINFO), hwnd, FLASHW_ALL | FLASHW_TIMERNOFG, 3, 0
            )
            user32.FlashWindowEx(ctypes.byref(info))
        except tk.TclError:
            pass

    def _apply_topmost(self):
        try:
            self.root.attributes("-topmost", bool(self.var_topmost.get()))
        except tk.TclError:
            pass


def _asset(name: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def main():
    # 把工作目录切到临时目录：搜狗等输入法会往"当前目录"写日志，别污染程序所在文件夹
    try:
        os.chdir(tempfile.gettempdir())
    except OSError:
        pass

    # 只允许一个实例：已经开着就把那个窗口拉到前台，然后静静退出
    _handle, already_running = _single_instance_guard()
    if already_running:
        _activate_existing_window()
        return

    try:  # HiDPI 下字体不糊
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    root = tk.Tk()
    root.title(WINDOW_TITLE)
    icon = _asset("icon.ico")
    if os.path.exists(icon):
        try:
            root.iconbitmap(default=icon)
        except tk.TclError:
            pass
    app = App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
