#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OCR-Typist Overlay (PyQt5) — letter-by-letter human typing
- Оверлей выбора рамки
- Печать ПО БУКВАМ (слово -> пробел), Enter в конце строки
- Человеческие задержки между БУКВАМИ и СЛОВАМИ
- Цель ввода фиксируется хоткеем (окно+точка), перед печатью — фокус
- Автонаблюдение: при смене первого слова печатем заново с якоря (без удаления)
"""

import os, sys, time, json, re, threading, random
from dataclasses import dataclass, asdict
from typing import Optional, List

import keyboard
import pyautogui
from PIL import Image, ImageOps, ImageFilter
import pytesseract
import mss

try:
    import win32gui, win32con
except Exception:
    win32gui = None
    win32con = None

# --- OCR ---
DEFAULT_LANG = "rus+eng"
PSM = 6
OEM = 3
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

REGION_FILE = "region.json"
TARGET_FILE = "typing_target.json"

# --- Hotkeys ---
HOTKEY_SELECT_REGION = "ctrl+alt+o"
HOTKEY_RECOGNIZE_PRINT = "ctrl+alt+p"
HOTKEY_TOGGLE_WATCH = "ctrl+alt+l"
HOTKEY_SET_TARGET = "ctrl+alt+k"
HOTKEY_EXIT = "esc"

# --- Human delays ---
CHAR_DELAY_MIN = 0.090
CHAR_DELAY_MAX = 0.170
CHAR_MICROPAUSE_EVERY = 11
CHAR_MICROPAUSE_RANGE = (0.05, 0.12)

WORD_DELAY_MIN = 0.02
WORD_DELAY_MAX = 0.11
MICROPAUSE_EVERY = 7
MICROPAUSE_RANGE = (0.15, 0.35)
LINE_DELAY = 0.05
WATCH_INTERVAL = 0.6

@dataclass
class Region:
    left: int; top: int; right: int; bottom: int
    @property
    def width(self): return max(0, self.right - self.left)
    @property
    def height(self): return max(0, self.bottom - self.top)
    def to_mss(self): return {"left": int(self.left), "top": int(self.top), "width": int(self.width), "height": int(self.height)}

def save_region(region: 'Region'):
    with open(REGION_FILE, "w", encoding="utf-8") as f:
        json.dump(asdict(region), f, ensure_ascii=False, indent=2)
    print(f"💾 Region saved: {region.left},{region.top} → {region.right},{region.bottom}")

def load_region() -> Optional['Region']:
    try:
        with open(REGION_FILE, "r", encoding="utf-8") as f:
            return Region(**json.load(f))
    except Exception:
        return None

def save_target(hwnd: Optional[int], x: int, y: int):
    data = {"hwnd": int(hwnd) if hwnd else None, "x": int(x), "y": int(y)}
    with open(TARGET_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"🎯 Typing target saved: hwnd={data['hwnd']} at ({data['x']},{data['y']})")

def load_target() -> Optional[dict]:
    try:
        with open(TARGET_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None

def capture_target_under_cursor():
    x, y = pyautogui.position()
    hwnd = None
    if win32gui:
        try:
            hwnd = win32gui.WindowFromPoint((x, y))
            hwnd = win32gui.GetAncestor(hwnd, win32con.GA_ROOT)
        except Exception:
            hwnd = None
    save_target(hwnd, x, y)

def focus_target():
    tgt = load_target()
    if not tgt:
        print("⚠️ Цель ввода не задана (нажми Ctrl+Alt+K в нужном поле). Печатаю в активное окно.")
        return
    x, y = tgt.get("x"), tgt.get("y")
    hwnd = tgt.get("hwnd")
    if hwnd and win32gui:
        try:
            win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
            win32gui.SetForegroundWindow(hwnd)
            time.sleep(0.05)
        except Exception as e:
            print(f"⚠️ Win32 focus failed: {e}")
    try:
        prev = pyautogui.position()
        pyautogui.click(x, y)
        time.sleep(0.03)
        pyautogui.moveTo(prev.x, prev.y, duration=0.0)
    except Exception as e:
        print(f"⚠️ click-to-focus failed: {e}")

# --- Overlay ---
def select_region_overlay_qt() -> Optional['Region']:
    from PyQt5 import QtCore, QtGui, QtWidgets
    class RubberBandOverlay(QtWidgets.QWidget):
        regionSelected = QtCore.pyqtSignal(int,int,int,int)
        def __init__(self):
            super().__init__(None, QtCore.Qt.WindowStaysOnTopHint | QtCore.Qt.FramelessWindowHint)
            self.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
            self.setWindowState(QtCore.Qt.WindowFullScreen)
            self._origin = QtCore.QPoint()
            self._rubber = QtWidgets.QRubberBand(QtWidgets.QRubberBand.Rectangle, self)
            self._sel = False; self._veil = QtGui.QColor(0,0,0,80)
        def paintEvent(self, e): QtGui.QPainter(self).fillRect(self.rect(), self._veil)
        def mousePressEvent(self, e):
            if e.button()==QtCore.Qt.LeftButton:
                self._origin = e.globalPos(); self._rubber.setGeometry(QtCore.QRect(self._origin, QtCore.QSize())); self._rubber.show(); self._sel=True
        def mouseMoveEvent(self, e):
            if self._sel: self._rubber.setGeometry(QtCore.QRect(self._origin, e.globalPos()).normalized())
        def mouseReleaseEvent(self, e):
            if e.button()==QtCore.Qt.LeftButton and self._sel:
                rect=self._rubber.geometry(); self._rubber.hide(); self._sel=False
                self.regionSelected.emit(rect.left(),rect.top(),rect.right(),rect.bottom()); self.close()
        def keyPressEvent(self, e):
            if e.key()==QtCore.Qt.Key_Escape: self.regionSelected.emit(-1,-1,-1,-1); self.close()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    overlay = RubberBandOverlay(); res={"region":None}
    overlay.regionSelected.connect(lambda l,t,r,b: res.update(region=None if l==-1 else Region(min(l,r),min(t,b),max(l,r),max(t,b))))
    overlay.show(); app.exec_(); return res["region"]

# --- OCR & typing ---
def preprocess(img: Image.Image) -> Image.Image:
    img = ImageOps.grayscale(img); img = ImageOps.autocontrast(img); img = img.filter(ImageFilter.MedianFilter(3)); img = img.filter(ImageFilter.SHARPEN); return img
def grab_region(region: 'Region') -> Image.Image:
    with mss.mss() as sct: shot = sct.grab(region.to_mss()); return Image.frombytes("RGB", shot.size, shot.rgb)
def ocr_lines(img: Image.Image) -> List[str]:
    cfg=f"--oem {OEM} --psm {PSM}"; text=pytesseract.image_to_string(img, lang=DEFAULT_LANG, config=cfg); lines=[ln.strip() for ln in text.splitlines()]; return [ln for ln in lines if ln.strip()]

def human_char_delay(i:int)->float:
    d = random.uniform(CHAR_DELAY_MIN, CHAR_DELAY_MAX)
    if CHAR_MICROPAUSE_EVERY > 0 and (i+1) % CHAR_MICROPAUSE_EVERY == 0:
        d += random.uniform(*CHAR_MICROPAUSE_RANGE)
    return d

def human_word_delay(i:int)->float:
    d = random.uniform(WORD_DELAY_MIN, WORD_DELAY_MAX)
    if MICROPAUSE_EVERY > 0 and (i+1) % MICROPAUSE_EVERY == 0:
        d += random.uniform(*MICROPAUSE_RANGE)
    return d

def type_word_letters(word: str):
    for idx, ch in enumerate(word):
        keyboard.write(ch, delay=0)
        time.sleep(human_char_delay(idx))

def type_line_words_letters(line: str, press_enter_at_end: bool = True):
    word_re = re.compile(r"\S+"); words = word_re.findall(line)
    for widx, w in enumerate(words):
        type_word_letters(w)
        keyboard.send("space")
        time.sleep(human_word_delay(widx))
    if press_enter_at_end:
        keyboard.send("enter")
        if LINE_DELAY: time.sleep(LINE_DELAY)

# --- Watch / anchored retype (no delete) ---
_watch_flag=False; _last_typed_line=""; _last_typed_len=0
def move_to_anchor_start():
    for _ in range(max(0,_last_typed_len)): keyboard.send("left")

def retype_line_anchored(new_line:str):
    global _last_typed_line,_last_typed_len
    focus_target(); move_to_anchor_start()
    word_re = re.compile(r"\S+"); words = word_re.findall(new_line)
    typed_len=0
    for widx, w in enumerate(words):
        type_word_letters(w)
        keyboard.send("space")
        typed_len += len(w) + 1
        time.sleep(human_word_delay(widx))
    _last_typed_line=new_line; _last_typed_len=typed_len

def watch_loop(region:'Region'):
    global _watch_flag,_last_typed_line,_last_typed_len
    print("👀 Watch ON. При изменении первого слова — печатаю новую строку с начала (без удаления).")
    while _watch_flag:
        try:
            lines=ocr_lines(preprocess(grab_region(region)))
            if lines:
                m1=re.search(r"\S+", _last_typed_line or ""); prev=m1.group(0) if m1 else ""
                m2=re.search(r"\S+", lines[0] or ""); curr=m2.group(0) if m2 else ""
                if prev and curr and prev!=curr:
                    print(f"↻ First-word change: '{prev}' → '{curr}' — retype anchored.")
                    retype_line_anchored(lines[0])
            time.sleep(WATCH_INTERVAL)
        except Exception as e:
            print(f"⚠️ watch_loop error: {e}"); time.sleep(WATCH_INTERVAL)

def recognize_and_type_once(region:'Region'):
    global _last_typed_line,_last_typed_len
    if not region or region.width==0 or region.height==0: print("⚠️ Рамка не выбрана или нулевая."); return
    print(f"🔎 OCR: {region.left},{region.top},{region.right},{region.bottom}")
    lines=ocr_lines(preprocess(grab_region(region)))
    if not lines: print("🫥 Пусто."); return
    print("📜 Построчно:"); [print(" ",ln) for ln in lines]
    for line in lines:
        focus_target()
        type_line_words_letters(line, press_enter_at_end=True)
    if lines:
        _last_typed_line=lines[0]; words=re.findall(r"\S+", _last_typed_line); _last_typed_len=sum(len(w) for w in words)+len(words)

def main():
    print("🚀 OCR-Typist Overlay (PyQt5) — letter-by-letter.")
    print(f"  {HOTKEY_SELECT_REGION} — выбрать рамку")
    print(f"  {HOTKEY_RECOGNIZE_PRINT} — разово распознать и печатать")
    print(f"  {HOTKEY_TOGGLE_WATCH} — включить/выключить автонаблюдение")
    print(f"  {HOTKEY_SET_TARGET} — задать цель ввода (окно+точка под курсором)")
    print(f"  {HOTKEY_EXIT} — выход")
    region=load_region()
    if region: print(f"📐 Рамка: {region.left},{region.top} → {region.right},{region.bottom}")
    else: print("📐 Рамка не выбрана (жми хоткей выбора).")
    def act_select_region():
        nonlocal region
        print("🖱 Overlay..."); r=select_region_overlay_qt()
        if r: region=r; save_region(region); print(f"✅ Рамка выбрана: {region.left},{region.top} → {region.right},{region.bottom}"); print(f"💡 Наведи на поле ввода и жми {HOTKEY_SET_TARGET}, затем {HOTKEY_RECOGNIZE_PRINT}.")
        else: print("❎ Отмена выбора.")
    def act_once():
        if not region: print("⚠️ Сначала выбери рамку."); return
        recognize_and_type_once(region)
    def act_toggle_watch():
        nonlocal region; 
        global _watch_flag
        if not region: print("⚠️ Сначала выбери рамку."); return
        _watch_flag=not _watch_flag; print(f"🔁 Watch: {'ON' if _watch_flag else 'OFF'}")
        if _watch_flag: threading.Thread(target=watch_loop, args=(region,), daemon=True).start()
    def act_set_target():
        capture_target_under_cursor()
    keyboard.add_hotkey(HOTKEY_SELECT_REGION, act_select_region)
    keyboard.add_hotkey(HOTKEY_RECOGNIZE_PRINT, act_once)
    keyboard.add_hotkey(HOTKEY_TOGGLE_WATCH, act_toggle_watch)
    keyboard.add_hotkey(HOTKEY_SET_TARGET, act_set_target)
    keyboard.wait(HOTKEY_EXIT); print("👋 Bye.")

if __name__=="__main__":
    try: main()
    except KeyboardInterrupt: print("\\n👋 Interrupted.")
