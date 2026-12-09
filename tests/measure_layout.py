# -*- coding: utf-8 -*-
"""测量布局：打印 root / 各行的 winfo_req*（请求尺寸）与 winfo_*（实际分配）。"""

import importlib.machinery
import importlib.util
import os
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(os.path.dirname(HERE), "typewriter.pyw")


def load():
    loader = importlib.machinery.SourceFileLoader("tw_layout", APP)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    m = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = m
    loader.exec_module(m)
    return m


tw = load()
root = tk.Tk()
app = tw.App(root)
root.update_idletasks()
root.update()


def dump(label, w):
    print(
        f"{label:14s} req={w.winfo_reqwidth():4d}x{w.winfo_reqheight():4d} "
        f"act={w.winfo_width():4d}x{w.winfo_height():4d} "
        f"at=({w.winfo_x()},{w.winfo_y()})"
    )


outer = root.winfo_children()[0]
print(f"root: {root.winfo_width()}x{root.winfo_height()}  req={root.winfo_reqwidth()}x{root.winfo_reqheight()}")
dump("outer", outer)
for i, child in enumerate(outer.winfo_children()):
    kind = child.winfo_class()
    try:
        gi = child.grid_info()
    except tk.TclError:
        gi = {}
    dump(f"{i}:{kind}", child)
    print(f"               grid row={gi.get('row')} pady={gi.get('pady')} sticky={gi.get('sticky')}")

print("\nrow configure:", {r: outer.grid_rowconfigure(r) for r in range(7)})
for r in range(7):
    try:
        print(f"  row {r} minsize={outer.grid_rowconfigure(r)['minsize']} weight={outer.grid_rowconfigure(r)['weight']}")
    except Exception as e:
        print("  err", e)

print("\ntext widget:", app.text.winfo_width(), "x", app.text.winfo_height(), "req", app.text.winfo_reqheight())
print("row1 (box) weight:", outer.grid_rowconfigure(1))
root.destroy()
