# -*- coding: utf-8 -*-
"""开发用冒烟测试：验证 typewriter.pyw 的 SendInput 引擎真的能逐字写入聚焦控件。

做法：自己开一个 tkinter 窗口 + Text，抢到前台后调用真实引擎打字，再读回内容比对。
如果抢不到前台焦点，会直接 SKIP（绝不往别人窗口乱打字）。
"""

import ctypes
import importlib.machinery
import importlib.util
import os
import sys
import time
import tkinter as tk
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(os.path.dirname(HERE), "typewriter.pyw")

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetAncestor.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = (wintypes.HWND,)

GA_ROOT = 2


def load_app():
    loader = importlib.machinery.SourceFileLoader("typewriter_app", APP)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


def main() -> int:
    tw = load_app()

    # 结构体布局自检
    size = ctypes.sizeof(tw.INPUT)
    expect = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    print(f"[1] sizeof(INPUT) = {size} (expect {expect})")
    if size != expect:
        print("FAIL: INPUT 结构体大小不对，SendInput 会失败")
        return 1

    root = tk.Tk()
    root.title("typewriter self-test target")
    root.geometry("560x240+160+160")
    text = tk.Text(root, font=("Consolas", 14), wrap="word")
    text.pack(fill="both", expand=True, padx=8, pady=8)
    root.attributes("-topmost", True)
    root.deiconify()
    root.lift()
    text.focus_force()

    got_focus = False
    for _ in range(15):
        root.update()
        root.focus_force()
        text.focus_force()
        time.sleep(0.06)
        hwnd = int(root.wm_frame(), 16)
        fg = user32.GetForegroundWindow()
        root_fg = user32.GetAncestor(fg, GA_ROOT) if fg else 0
        if root_fg and root_fg == hwnd:
            got_focus = True
            break
        user32.SetForegroundWindow(hwnd)

    if not got_focus:
        print("SKIP: 拿不到前台焦点（可能无人值守桌面），不改动任何窗口。")
        root.destroy()
        return 0
    print("[2] 已抢到前台焦点，开始注入")

    sample = "测试abc123，中文标点！\n第二行😀end"
    ev = tw.threading.Event()
    t0 = time.perf_counter()
    ok = tw.Typist(ev).run(sample, interval_ms=40, jitter=0.2, on_progress=None)
    elapsed = time.perf_counter() - t0

    for _ in range(20):
        root.update()
        time.sleep(0.02)

    typed = text.get("1.0", "end-1c")
    print(f"[3] 期望 {len(sample)} 字 / 实际 {len(typed)} 字，用时 {elapsed:.2f}s")
    print(f"    期望: {sample!r}")
    print(f"    实际: {typed!r}")

    good = typed == sample and ok
    if not good:
        print("FAIL: 注入内容与期望不一致")
        root.destroy()
        return 1

    # 停止能力：长文本 + 立刻 stop
    text.delete("1.0", "end")
    ev2 = tw.threading.Event()
    long_text = "ab" * 200
    ev2.set()
    t1 = time.perf_counter()
    tw.Typist(ev2).run(long_text, interval_ms=30, jitter=0)
    cancel_ms = (time.perf_counter() - t1) * 1000
    print(f"[4] stop_event 已置位时立刻返回，耗时 {cancel_ms:.0f}ms（<200ms 为通过）")
    if cancel_ms > 200:
        print("FAIL: 停止响应太慢")
        root.destroy()
        return 1

    print("PASS: 引擎可用")
    root.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())
