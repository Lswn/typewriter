# -*- coding: utf-8 -*-
"""验证三件事：置顶开关、最小化/恢复的状态同步、单实例（单实例另用 bat 测）。"""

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
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.IsIconic.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetTopWindow.argtypes = (wintypes.HWND,)
user32.GetTopWindow.restype = wintypes.HWND
user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetWindow.restype = wintypes.HWND


def load():
    loader = importlib.machinery.SourceFileLoader("tw_ui3", APP)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    m = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = m
    loader.exec_module(m)
    return m


def pump(root, seconds):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.01)


def main() -> int:
    tw = load()
    root = tk.Tk()
    root.title(tw.WINDOW_TITLE)
    app = tw.App(root)
    root.update()
    hwnd = int(root.wm_frame(), 16)
    fails = []

    # --- 1) 置顶开关 ---
    print("[1] 置顶开关")
    app.var_topmost.set(True)
    app._apply_topmost()
    root.update()
    on = int(root.attributes("-topmost"))
    app.var_topmost.set(False)
    app._apply_topmost()
    root.update()
    off = int(root.attributes("-topmost"))
    print(f"    勾选后 topmost={on}，取消后 topmost={off}")
    if not (on == 1 and off == 0):
        fails.append("置顶开关无效")

    # --- 2) 最小化 / 恢复 / 再次最小化 ---
    print("[2] 最小化→恢复→再次最小化")
    app._on_text_activity()
    app.text.delete("1.0", "end")
    app.text.insert("1.0", "abc")
    app.var_minimize.set(True)
    app.var_restore.set(True)
    app.var_countdown.set(5)  # 拉长，避免真的开始打字

    app.start()
    pump(root, 0.4)
    ic1 = bool(user32.IsIconic(hwnd))
    print(f"    启动后 IsIconic={ic1}（应为 True）")
    if not ic1:
        fails.append("启动后没有最小化")

    app.stop()
    pump(root, 0.2)
    app._restore_window()
    pump(root, 0.4)
    ic2 = bool(user32.IsIconic(hwnd))
    vis2 = bool(user32.IsWindowVisible(hwnd))
    print(f"    恢复后 IsIconic={ic2}（应 False） IsWindowVisible={vis2}（应 True） tk状态={root.state()}")
    if ic2 or not vis2:
        fails.append("恢复窗口失败")

    # 关键回归：恢复之后必须还能再次最小化（否则第二次运行会盖上目标窗口）
    app.start()
    pump(root, 0.4)
    ic3 = bool(user32.IsIconic(hwnd))
    print(f"    再次启动后 IsIconic={ic3}（应 True）")
    if not ic3:
        fails.append("恢复后无法再次最小化（Tk 状态没同步）")
    app.stop()
    pump(root, 0.2)
    app._restore_window()
    pump(root, 0.3)

    # --- 3) 不勾选最小化时，打完也要把窗口提到前面 ---
    print("[3] 未勾选最小化时，完成后应显示并置前")
    app.var_minimize.set(False)
    app.var_restore.set(True)
    app.var_countdown.set(1)
    app.var_interval.set(10)
    app.text.delete("1.0", "end")
    app.text.insert("1.0", "xy")

    # 把本窗口压到另一个窗口后面，模拟"被目标窗口盖住"
    other = tk.Toplevel(root)
    other.geometry("320x220+120+120")
    other.lift()
    root.update()
    root.lower()
    root.update()
    other_hwnd = int(other.wm_frame(), 16)

    def z_index(target):
        GW_HWNDNEXT = 2
        h = user32.GetTopWindow(None)
        i = 0
        while h:
            if h == target:
                return i
            h = user32.GetWindow(h, GW_HWNDNEXT)
            i += 1
        return -1

    before = (z_index(hwnd), z_index(other_hwnd))
    app.start()
    deadline = time.time() + 8
    while time.time() < deadline and app.state != "done":
        pump(root, 0.05)
    pump(root, 0.4)
    after = (z_index(hwnd), z_index(other_hwnd))
    raised = after[0] != -1 and after[1] != -1 and after[0] < after[1]
    print(f"    state={app.state} IsIconic={bool(user32.IsIconic(hwnd))}")
    print(f"    Z序 完成前 本窗={before[0]} 目标={before[1]} → 完成后 本窗={after[0]} 目标={after[1]}")
    print(f"    是否已提到目标窗口之前: {raised}")
    if app.state != "done":
        fails.append("流程没跑完")
    if not raised:
        fails.append("完成后没有提到最前")
    other.destroy()
    root.destroy()

    print()
    if fails:
        print("FAIL: " + "；".join(fails))
        return 1
    print("PASS: 置顶 / 最小化恢复 / 再次最小化 均正常")
    return 0


if __name__ == "__main__":
    sys.exit(main())
