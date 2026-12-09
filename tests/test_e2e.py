# -*- coding: utf-8 -*-
"""端到端测试：驱动真实的 App 走完 开始→倒计时→最小化→逐字输入 的整条链路。

不依赖剪贴板：直接把文本塞进 App 的文本框，然后 start()。
安全措施：只有在确认"目标窗口真的在前台"时才让它继续；否则立刻取消，绝不把字打到别人窗口。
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
user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(wintypes.INT), ctypes.c_int)
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.IsIconic.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsWindowVisible.restype = wintypes.BOOL

GA_ROOT = 2


def load_app():
    loader = importlib.machinery.SourceFileLoader("tw_e2e", APP)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    m = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = m
    loader.exec_module(m)
    return m


def foreground_root():
    fg = user32.GetForegroundWindow()
    return user32.GetAncestor(fg, GA_ROOT) if fg else 0


def pump(root, seconds):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.01)


def focus_hwnd(root, win, widget=None, tries=20):
    """把 win 抢到前台，返回是否成功。"""
    want = int(win.wm_frame(), 16)
    for _ in range(tries):
        root.update()
        win.deiconify()
        win.lift()
        win.focus_force()
        if widget is not None:
            widget.focus_force()
        root.update()
        time.sleep(0.05)
        if foreground_root() == want:
            return True
        user32.SetForegroundWindow(want)
    return False


def main() -> int:
    tw = load_app()
    root = tk.Tk()
    app = tw.App(root)
    root.update()

    # 目标窗口（模拟"网页上的文本框"）
    top = tk.Toplevel(root)
    top.title("e2e-target")
    top.geometry("520x220+140+140")
    target = tk.Text(top, font=("Consolas", 13), wrap="word")
    target.pack(fill="both", expand=True)
    root.update()

    sample = "端到端：中文abc，标点！\n第二行OK"

    # 准备 App 内容与参数
    app._on_text_activity()  # 去掉占位符
    app.text.delete("1.0", "end")
    app.text.insert("1.0", sample)
    app.var_interval.set(40)
    app.var_jitter.set(False)
    app.var_countdown.set(1)
    app.var_minimize.set(True)
    app.var_restore.set(True)
    root.update()

    print(f"[1] App 内文本 {len(app.get_text())} 字: {app.get_text()!r}")
    if app.get_text() != sample:
        print("FAIL: App 文本框内容不对")
        return 1

    if not focus_hwnd(root, top, target):
        print("SKIP: 目标窗口拿不到前台焦点，已取消（不改动任何窗口）")
        root.destroy()
        return 0
    print("[2] 目标窗口已在前台")

    app.start()
    pump(root, 0.35)
    print(f"[3] start() 后 state={app.state} root窗口={root.state()}")

    # 打字前必须确认前台仍然是目标窗口，否则中止
    want = int(top.wm_frame(), 16)
    if foreground_root() != want:
        print("ABORT: 前台不是目标窗口，立刻停止，避免打错窗口")
        app.stop()
        pump(root, 0.2)
        root.destroy()
        return 1

    deadline = time.time() + 20
    last = -1
    while time.time() < deadline and app.state != "done":
        pump(root, 0.05)
        if app._done != last:
            last = app._done
            print(f"    进度 {app._done}/{app._total} state={app.state} fg={foreground_root()} want={want}")
        if foreground_root() != want:
            print("ABORT: 打字过程中前台变了，停止")
            app.stop()
            break

    pump(root, 0.3)
    typed = target.get("1.0", "end-1c")
    print(f"[4] state={app.state} 期望 {len(sample)} 字 / 实际 {len(typed)} 字")
    print(f"    期望: {sample!r}")
    print(f"    实际: {typed!r}")
    if typed != sample or app.state != "done":
        print("FAIL: 端到端结果不一致")
        root.destroy()
        return 1
    print("[5] 端到端输入正确")

    # 打完后不能抢走前台焦点（否则用户接着打字就被打断）
    root_hwnd = int(root.wm_frame(), 16)
    still_target = foreground_root() == int(top.wm_frame(), 16)
    restored = bool(user32.IsWindowVisible(root_hwnd)) and not bool(user32.IsIconic(root_hwnd))
    print(f"[5b] 完成后：前台仍是目标窗口={still_target} 主窗口已恢复显示={restored}")
    if not still_target:
        print("FAIL: 打完字后抢走了前台焦点")
        root.destroy()
        return 1

    # 全局热键 F9：用 SendInput 模拟一次快速点按，检查是否被捕获
    target.delete("1.0", "end")
    app.text.delete("1.0", "end")
    app.text.insert("1.0", "热键")
    app.var_countdown.set(3)  # 拉长倒计时，避免真的开始打字
    root.update()
    if not focus_hwnd(root, top, target):
        print("SKIP: 热键测试拿不到前台焦点")
        root.destroy()
        return 0

    ev = tw.threading.Event()
    tw.Typist(ev)  # 仅为确认模块可用
    # 发送 F9 按下+抬起（极快点按，考验轮询的边沿检测）
    tw._send([tw._vk_input(tw.VK_F9, False), tw._vk_input(tw.VK_F9, True)])
    pump(root, 0.4)
    print(f"[6] 模拟 F9 后 state={app.state}")
    got_hotkey = app.state in ("countdown", "typing")
    if not got_hotkey:
        print("FAIL: 全局热键 F9 没有被捕获")
        root.destroy()
        return 1
    app.stop()
    pump(root, 0.2)
    print(f"[7] stop() 后 state={app.state}")

    # 打字进行中按 F10：必须立刻刹车，且不再有后续字符
    target.delete("1.0", "end")
    long_text = "0123456789" * 30  # 300 字
    app.text.delete("1.0", "end")
    app.text.insert("1.0", long_text)
    app.var_countdown.set(1)
    app.var_interval.set(25)
    root.update()
    if not focus_hwnd(root, top, target):
        print("SKIP: 停止测试拿不到前台焦点")
        root.destroy()
        return 0

    app.start()
    deadline = time.time() + 10
    while time.time() < deadline and not (app.state == "typing" and app._done >= 20):
        pump(root, 0.02)
    app.stop()
    pump(root, 0.5)
    len1 = len(target.get("1.0", "end-1c"))
    pump(root, 0.4)
    len2 = len(target.get("1.0", "end-1c"))
    print(f"[8] 中途停止：state={app.state} 已打 {len1} 字（总 300），0.4s 后 {len2} 字")
    if app.state != "idle" or not (0 < len1 < 300) or len1 != len2:
        print("FAIL: 中途停止不干净")
        root.destroy()
        return 1
    print("[9] 中途停止正常，无残留输入")

    print("PASS: 端到端 / 热键 / 中途停止 全部正常")
    root.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())
