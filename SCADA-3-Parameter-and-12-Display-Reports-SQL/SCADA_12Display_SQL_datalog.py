#!/usr/bin/env python3
"""
========================================================================
  HMI PANEL - Sampling Style Display  (TEMP / RH / DP)
  Modbus TCP Live Data Panel - 12 INDEPENDENT DISPLAYS tiled inside
  ONE single full-screen window (sized to your monitor's resolution).
========================================================================

WHAT'S IN THIS VERSION
------------------------
1. ONE borderless, full-screen main window, sized exactly to your
   screen resolution - no OS title bar, no minimize/close buttons.
   Use File > Exit in the top menu to quit (with a confirmation prompt) -
   the software will never close itself automatically or on a stray key.
2. 12 independent display panels tiled in a 4-column x 3-row grid, all
   visible at once with NO scrolling. Each panel has its own IP/Port/
   Slave ID, its own 9 addresses, its own labels, its own config file
   (hmi_config_display1.json ... hmi_config_display12.json).
3. Font, dot and spacing sizes are computed automatically from the
   ACTUAL pixel size each panel gets on your specific screen, so TEMP,
   RH and DP always fit completely and are never clipped/hidden - on
   a small laptop screen everything simply gets a little smaller; on
   a large monitor it gets a little bigger and easier to read.
4. Each panel has its own small Connection / Address / Labels / Help
   menu, hidden by default to save space, that pops up only while the
   mouse hovers near the top of that panel.
5. A single shared "File" menu at the top of the screen holds
   Save All / Save-As / Load / Reload / Exit for all 12 displays.
   A "Settings" menu holds "Global Communication Settings" (push one
   IP, Port, Register Type, Data Type and Byte Order to ALL 12
   displays in one step, with a starting Slave ID that auto-increments
   per display: 1, 2, 3 ... 12 - and reconnects all of them right
   away). "Connect All 12 Displays" / "Disconnect All 12 Displays"
   are available both in that Settings menu AND as two bright,
   one-click buttons sitting directly on the main bar.
6. Simulation Mode has been removed completely - every display always
   shows only the real, present values read live from the field. If a
   display cannot reach its device, its values are simply left blank
   (never fake, never stale) and it keeps retrying quietly in the
   background - it will never block or prevent the rest of the
   software from opening.
7. A cohesive dark, high-contrast control-room theme matched to the
   "ModSim Pro X" reference app's colour scheme (near-black #1b1f24
   background, #2b2f34 menu/status chrome, #2563eb blue accent on
   every primary button and menu highlight). Each parameter
   (TEMP / RH / DP) additionally keeps its own accent colour and a
   thin coloured rail so the three rows are instantly told apart at a
   glance, even across 12 displays at once.
8. STARTUP MENU SCREEN: the software now opens on a full-screen START
   MENU with big buttons centred on the screen (LIVE DISPLAY / ALARMS /
   EXIT) - not a top toolbar. The 12-panel Live Display is built
   progressively in the background, one panel per tick, while this
   menu is showing, so the window itself appears on screen almost
   instantly instead of freezing while all 12 panels are constructed.
   Pressing LIVE DISPLAY instantly raises the fully (or nearly fully)
   built display grid.
9. FULL-SCREEN ALARM / EVENT LOG, opened from an ALARMS button on the
   start menu and on the Live Display's top bar (with a live
   unacknowledged-count badge). Styled like a SCADA alarm banner:
     - ACTIVE ALARMS list - LIVE alarms only (display connected and
       still out of limits). Unacknowledged ones are shown in a
       bright, blinking colour (red = HIGH, yellow = LOW); once
       acknowledged they drop to a dim, steady colour but stay on
       THIS list - never the Event Log - for as long as they stay live.
     - EVENT LOG - CLOSED alarms only, one permanent row each: either
       returned to NORMAL (value back within limits) or DISCONNECTED
       (its display went offline while the alarm was still active -
       the disconnect date/time and last known PV are recorded in the
       Ack/Disconnect Date-Time and PV columns). A still-live alarm
       never appears here.
     - A 5-second beep sounds automatically the instant any new alarm
       is raised (Windows: winsound; other platforms: terminal/Tk bell).
10. PERFORMANCE: startup and general responsiveness were reworked -
    panels are built one at a time on idle ticks instead of all at
    once, and the mouse-hover watcher for the per-panel config menus
    now reads cached, periodically-refreshed panel geometry instead of
    calling winfo_rootx/rooty/width/height for all 12 panels on every
    single pixel of mouse movement.

REQUIREMENTS
------------
    pip install pymodbus

RUN
---
    python hmi_modbus_panel.py
========================================================================
"""

import json
import os
import struct
import sys
import subprocess
import threading
import queue
import time
import traceback
import datetime
import itertools
import collections
import sqlite3
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

try:
    from pymodbus.client import ModbusTcpClient
    PYMODBUS_AVAILABLE = True
except Exception:
    ModbusTcpClient = None
    PYMODBUS_AVAILABLE = False

# Optional Windows beeper for alarm sounds - falls back to the terminal
# bell / Tk bell() on non-Windows platforms so the app never crashes
# because of the sound feature.
try:
    import winsound
    HAS_WINSOUND = True
except Exception:
    winsound = None
    HAS_WINSOUND = False


if getattr(sys, "frozen", False):
    # Running as a PyInstaller --onefile EXE: __file__ would point
    # inside the temporary _MEIPASS extraction folder, which is deleted
    # the moment the program closes. Anything saved there (config JSONs,
    # the SQLite database) would be silently lost every single run.
    # sys.executable is the real, permanent path of the .exe itself, so
    # config files and the database are kept right next to it instead.
    SCRIPT_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------
# Multi-display layout: 12 panels tiled in a 4 x 3 grid, all inside a
# single full-screen window sized to the actual screen resolution.
# ---------------------------------------------------------------------
NUM_DISPLAYS = 12
GRID_COLS = 4
GRID_ROWS = 3
MAIN_MENU_HEIGHT = 44
HINT_STRIP_HEIGHT = 22
ACCENT_LINE_HEIGHT = 2
# Total vertical space the Live Display screen's top bar actually
# consumes (hint strip + button bar + accent line). This MUST be the
# number subtracted when working out how tall each panel really is -
# using anything smaller here is exactly what causes TEMP/RH/DP text
# to get clipped: the font would be sized for more room than panels
# actually have.
LIVE_TOP_TOTAL_HEIGHT = HINT_STRIP_HEIGHT + MAIN_MENU_HEIGHT + ACCENT_LINE_HEIGHT

# How close (in pixels) the mouse must be to the TOP of a panel before
# that panel's configuration menu bar pops into view.
HOVER_ZONE_PX = 34

# How often (seconds) each display's TEMP/RH/DP is sampled into its
# rolling trend-history buffer for the Trends screen - independent of
# the Report screen's configurable logging interval.
TREND_SAMPLE_SECONDS = 5

# The panel layout was designed against this reference size. Every
# panel's fonts/paddings are scaled from this baseline to whatever
# pixel size that panel actually gets on the real screen.
REF_PANEL_W = 480
REF_PANEL_H = 300
MIN_FONT_SCALE = 0.55
MAX_FONT_SCALE = 1.5


def default_config_path(suffix):
    return os.path.join(SCRIPT_DIR, f"hmi_config_{suffix}.json")


# Single local SQLite database file, stored right next to the config
# files, that now holds the permanent history (Event Log alarms, Audit
# Trail entries, Trend samples) instead of only living in RAM. All
# writes go through a dedicated background thread (see PanelDatabase
# below) so DB I/O never blocks the UI or the Modbus polling loop.
DB_PATH = os.path.join(SCRIPT_DIR, "hmi_panel_data.db")


REGISTER_TYPES = ["Holding Register", "Input Register", "Coil"]
DATA_TYPES = [
    "16-bit Unsigned",
    "16-bit Signed",
    "32-bit Unsigned",
    "32-bit Signed",
    "32-bit Float",
]
BYTE_ORDERS = ["AB CD", "CD AB", "BA DC", "DC BA"]
DECIMALS_OPTIONS = [0, 1, 2, 3, 4]

# Classic Modicon / ModScan addressing bases
MODICON_BASES = {"Holding Register": 40001, "Input Register": 30001, "Coil": 1}

PARAM_KEYS = {
    "temp": ("temp_live", "temp_high", "temp_low"),
    "rh":   ("rh_live",   "rh_high",   "rh_low"),
    "dp":   ("dp_live",   "dp_high",   "dp_low"),
}


def make_default_config(title="Sampling-1 (E)", slave_id=1):
    return {
        "connection": {
            "ip": "192.168.1.10",
            "port": 502,
            "slave_id": slave_id,
            "register_type": "Holding Register",
            "data_type": "16-bit Unsigned",
            "byte_order": "AB CD",
        },
        "addresses": {
            "temp_live": {"address": 40001, "decimals": 1},
            "temp_high": {"address": 40002, "decimals": 1},
            "temp_low":  {"address": 40003, "decimals": 1},
            "rh_live":   {"address": 40004, "decimals": 1},
            "rh_high":   {"address": 40005, "decimals": 1},
            "rh_low":    {"address": 40006, "decimals": 1},
            "dp_live":   {"address": 40007, "decimals": 1},
            "dp_high":   {"address": 40008, "decimals": 1},
            "dp_low":    {"address": 40009, "decimals": 1},
        },
        "labels": {
            "title": title,
            "ahu_tag": "AHU 68",
            "location_tag": "Men Entry-1 (E)",
            "device_id": "D011",
            "temp_name": "TEMP", "temp_unit": "(\u00b0C)",
            "rh_name": "RH",     "rh_unit": "(%)",
            "dp_name": "DP",     "dp_unit": "(mmWC)",
        },
    }


# ---------------------------------------------------------------------
# ---------------------------------------------------------------------
# Colours - matched to the "ModSim Pro X" reference theme (its
# themes/dark.py Qt stylesheet): #1b1f24 app background, #2b2f34 menu/
# toolbar/status chrome, #30343b input fields, and a #2563eb blue
# accent (hover #3b82f6) for every primary action. Applied here to
# every equivalent element: main bar, per-panel status bar, hover
# menu, cards, and buttons. Alarm colours (red/yellow) and the
# CONNECTED-green status stay as-is - they're safety/status signals
# the reference app doesn't have, and mixing them with the blue accent
# would make alarms harder to tell apart from ordinary UI chrome.
# ---------------------------------------------------------------------
COL_BG_OUTER      = "#1b1f24"   # app / window background (== QMainWindow, QWidget)
COL_PANEL_BG      = "#20252b"   # card body (== QTableView background)
COL_PANEL_BORDER  = "#444444"   # card outline (== QLineEdit/QComboBox border, gridline-color)
COL_WHITE         = "#ffffff"   # primary text on dark backgrounds (== QWidget color: white)
COL_MUTED         = "#9aa4b0"   # secondary / hint text on dark backgrounds
COL_BLUE_LINE     = "#33383f"   # subtle divider between TEMP/RH/DP blocks

COL_TOPBAR_BG     = "#2b2f34"   # per-panel status strip AND main menu bar (== QMenuBar/QToolBar/QStatusBar)
COL_MENUBAR_BG    = "#30343b"   # per-panel hover config menu (== QLineEdit/QComboBox background)
COL_MENU_HOVER    = "#B1B3B8"   # menubutton hover background (== QMenuBar::item:selected / QPushButton:hover)

COL_TITLE_NORM    = "#2b2f34"   # panel title strip - idle / disconnected
COL_TITLE_LIVE    = "#1e6b45"   # panel title strip - connected / live (kept green = "running OK")

COL_GREEN         = "#03fa72"   # connected / OK status (kept distinct from the blue UI accent)
COL_RED           = "#f80606"   # alarm HIGH / disconnected
COL_YELLOW        = "#ffcc4d"   # alarm LOW
COL_ACCENT_BLUE   = "#2563eb"   # primary accent - buttons, links, main-bar underline (== QPushButton)
COL_ACCENT_BLUE_HOVER = "#3b82f6"   # accent hover/pressed state (== QPushButton:hover)
COL_HOVER_STRIP   = "#3b82f6"   # per-panel "hover here" hint strip - now the theme's own accent colour

# One distinct accent colour per parameter so TEMP / RH / DP are still
# instantly told apart at a glance - kept separate from the blue UI
# accent above so functional colour-coding doesn't get lost in the
# reskin. Happy to make these blue-monochrome too if you'd prefer an
# exact 1:1 match with the reference app.
PARAM_ACCENT = {
    "temp": "#ff9f45",   # warm orange
    "rh":   "#4fc3f7",   # cyan
    "dp":   "#b18cff",   # violet
}
COL_ORANGE = PARAM_ACCENT["temp"]   # kept for any external reference

# ---------------------------------------------------------------------
# Alarm banner / event-log colours - SCADA style: a LIVE (unacknowledged)
# alarm is shown bright/blinking; once acknowledged it drops to a dim,
# steady colour but stays visible until the condition actually clears.
# ---------------------------------------------------------------------
COL_ALARM_BRIGHT_RED    = "#ff1f1f"   # unacknowledged HIGH alarm
COL_ALARM_DIM_RED       = "#7a2222"   # acknowledged HIGH alarm
COL_ALARM_BRIGHT_YELLOW = "#ffd60a"   # unacknowledged LOW alarm
COL_ALARM_DIM_YELLOW    = "#7a6a20"   # acknowledged LOW alarm
COL_ALARM_NORMAL_TEXT   = "#7fe0a3"   # returned-to-normal row text
COL_ALARM_ROW_BG_UNACK  = "#3a1010"   # row background - bright/live
COL_ALARM_ROW_BG_ACK    = "#20252b"   # row background - acknowledged
COL_MENU_SCREEN_BG      = "#12151a"   # centre start-menu background




# =======================================================================
# Register decoding helpers
# =======================================================================
def swap_word_bytes(word):
    return ((word & 0xFF) << 8) | ((word >> 8) & 0xFF)


def decode_registers(regs, data_type, byte_order):
    if data_type == "16-bit Unsigned":
        return float(regs[0])
    if data_type == "16-bit Signed":
        v = regs[0]
        return float(v - 0x10000 if v >= 0x8000 else v)

    r0, r1 = regs[0], regs[1]
    if byte_order == "AB CD":
        w0, w1 = r0, r1
    elif byte_order == "CD AB":
        w0, w1 = r1, r0
    elif byte_order == "BA DC":
        w0, w1 = swap_word_bytes(r0), swap_word_bytes(r1)
    elif byte_order == "DC BA":
        w0, w1 = swap_word_bytes(r1), swap_word_bytes(r0)
    else:
        w0, w1 = r0, r1

    raw = struct.pack(">HH", w0, w1)
    if data_type == "32-bit Float":
        return struct.unpack(">f", raw)[0]
    if data_type == "32-bit Unsigned":
        return float(struct.unpack(">I", raw)[0])
    if data_type == "32-bit Signed":
        return float(struct.unpack(">i", raw)[0])
    return float(regs[0])


def registers_needed(data_type):
    return 2 if data_type.startswith("32-bit") else 1


def encode_registers(value, data_type, byte_order):
    """The reverse of decode_registers() - turns a plain number back into
    the register word(s) that need to be written to the device, using
    the exact same data-type / byte-order convention used to read it."""
    if data_type == "16-bit Unsigned":
        return [int(round(value)) & 0xFFFF]
    if data_type == "16-bit Signed":
        v = int(round(value))
        if v < 0:
            v += 0x10000
        return [v & 0xFFFF]

    if data_type == "32-bit Float":
        raw = struct.pack(">f", float(value))
    elif data_type == "32-bit Unsigned":
        raw = struct.pack(">I", int(round(value)) & 0xFFFFFFFF)
    elif data_type == "32-bit Signed":
        raw = struct.pack(">i", int(round(value)))
    else:
        raw = struct.pack(">HH", int(round(value)) & 0xFFFF, 0)

    w0, w1 = struct.unpack(">HH", raw)
    if byte_order == "AB CD":
        r0, r1 = w0, w1
    elif byte_order == "CD AB":
        r0, r1 = w1, w0
    elif byte_order == "BA DC":
        r0, r1 = swap_word_bytes(w0), swap_word_bytes(w1)
    elif byte_order == "DC BA":
        r0, r1 = swap_word_bytes(w1), swap_word_bytes(w0)
    else:
        r0, r1 = w0, w1
    return [r0, r1]


# =======================================================================
# Tiny, dependency-free PDF writer - used by "Export PDF" on the Report
# screen, the Alarm Event Log, and the Trends screen. Writes raw PDF
# syntax directly (Courier text + simple vector line charts, letter-
# size pages) so nothing beyond pymodbus ever needs to be pip-installed
# for this software to work. (Trends screenshots separately use Pillow,
# if available - see take_trends_screenshot in main()).
# =======================================================================
def _pdf_escape(s):
    return str(s).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


PAGE_SIZES = {
    "portrait": (612, 792),
    "landscape": (792, 612),
}


def _pdf_text_stream(lines, top_y=760, line_height=12, font_size=9, left_x=36):
    stream = ["BT", f"/F1 {font_size} Tf", f"1 0 0 1 {left_x} {top_y} Tm", f"{line_height} TL"]
    for i, ln in enumerate(lines):
        if i > 0:
            stream.append("T*")
        stream.append(f"({_pdf_escape(ln)}) Tj")
    stream.append("ET")
    return "\n".join(stream).encode("latin-1", errors="replace")


def _pdf_footer_cmds(page_w, footer_left, page_num, page_count, side_margin=32):
    """Standard report footer: left = report/software name, right = 'Page N of M'."""
    cmds = []
    cmds += ["0.7 0.7 0.7 RG", "0.4 w",
             f"{side_margin:.1f} 26.0 m {page_w - side_margin:.1f} 26.0 l S"]
    if footer_left:
        cmds += ["BT", "/F1 7.5 Tf", "0.35 0.35 0.35 rg",
                 f"1 0 0 1 {side_margin:.1f} 15.0 Tm", f"({_pdf_escape(footer_left)}) Tj", "ET"]
    if page_num and page_count:
        ptext = f"Page {page_num} of {page_count}"
        tw = len(ptext) * 7.5 * 0.55
        px = page_w - side_margin - tw
        cmds += ["BT", "/F1 7.5 Tf", "0.35 0.35 0.35 rg",
                 f"1 0 0 1 {px:.1f} 15.0 Tm", f"({_pdf_escape(ptext)}) Tj", "ET"]
    return cmds


# ---- Stylish report colour theme (0..1 RGB, used by _pdf_table_page) ----
PDF_ACCENT       = (0.145, 0.388, 0.922)   # brand blue - accent bar / info box edge
PDF_HEADER_BG    = (0.106, 0.145, 0.216)   # dark navy - table header band
PDF_HEADER_TEXT  = (1.0, 1.0, 1.0)         # white header text
PDF_HEADER_SUB   = (0.75, 0.80, 0.90)      # pale blue-grey - unit sub-text in header
PDF_TITLE_TEXT   = (0.106, 0.145, 0.216)   # dark navy - report title
PDF_INFO_TEXT    = (0.30, 0.33, 0.38)      # slate grey - metadata lines
PDF_ROW_TEXT     = (0.12, 0.13, 0.15)      # near-black - data cell text
PDF_ZEBRA_BG     = (0.933, 0.953, 0.988)   # very light blue-grey - alternate rows
PDF_GRID_LINE    = (0.72, 0.75, 0.80)      # light grey-blue - inner grid lines
PDF_OUTER_BORDER = (0.106, 0.145, 0.216)   # dark navy - outer table border
PDF_INFO_BOX_BG  = (0.955, 0.965, 0.985)   # near-white blue tint - metadata panel


def _pdf_fit_text(text, width_pt, font_size, bold=False):
    """Truncate text (with an ellipsis) so it doesn't overrun its cell.
    Helvetica is proportional, so this uses an average-width estimate -
    generous enough in practice not to clip real report values."""
    text = str(text)
    avg_w = font_size * (0.62 if bold else 0.56)
    max_chars = max(1, int((width_pt - 6) / avg_w))
    if len(text) <= max_chars:
        return text
    if max_chars <= 1:
        return text[:max_chars]
    return text[:max_chars - 1] + "\u2026"


def _pdf_table_page(page_w, page_h, title, info_lines, headers, units, col_widths_pt, rows,
                     row_colors=None, title_font_size=15, side_margin=32, grid_lines=True,
                     first_page=True, footer_left=None, page_num=None, page_count=None):
    """
    Renders ONE full page of a clean, stylish, table-based report: a
    bold navy title with a blue accent bar, a soft metadata panel (page
    1 only), and a proper gridded data table - dark shaded header band
    with white bold column names (+ unit sub-labels), light zebra
    striping on alternating rows, thin grid lines between every cell,
    and a solid outer border - repeated on every continuation page so
    the table is always fully readable on its own. Data rows can still
    carry a custom background tint (e.g. to flag alarm rows), which
    takes priority over the normal zebra striping.
    """
    if isinstance(info_lines, str):
        info_lines = [info_lines] if info_lines else []
    cmds = []
    table_w = sum(col_widths_pt)
    x0 = side_margin
    y = page_h - 44

    if first_page:
        if title:
            cmds += ["BT", "/F2 " + f"{title_font_size} Tf", " ".join(f"{c:.3f}" for c in PDF_TITLE_TEXT) + " rg",
                     f"1 0 0 1 {x0:.1f} {y:.1f} Tm", f"({_pdf_escape(title)}) Tj", "ET"]
            y -= title_font_size + 6
            # Accent bar directly under the title.
            cmds += [" ".join(f"{c:.3f}" for c in PDF_ACCENT) + " rg",
                     f"{x0:.1f} {y:.1f} {table_w:.1f} 2.6 re f"]
            y -= 14
        if info_lines:
            box_line_h = 12.5
            box_h = len(info_lines) * box_line_h + 12
            cmds += [" ".join(f"{c:.3f}" for c in PDF_INFO_BOX_BG) + " rg",
                     f"{x0:.1f} {y - box_h:.1f} {table_w:.1f} {box_h:.1f} re f",
                     " ".join(f"{c:.3f}" for c in PDF_ACCENT) + " rg",
                     f"{x0:.1f} {y - box_h:.1f} 2.6 {box_h:.1f} re f"]
            ty = y - 13
            for ln in info_lines:
                cmds += ["BT", "/F1 8.7 Tf", " ".join(f"{c:.3f}" for c in PDF_INFO_TEXT) + " rg",
                         f"1 0 0 1 {x0 + 12:.1f} {ty:.1f} Tm", f"({_pdf_escape(ln)}) Tj", "ET"]
                ty -= box_line_h
            y -= box_h + 14
        else:
            y -= 6

    header_font = 8.4
    row_font = 8.2
    row_h = row_font + 8.5
    has_units = any(units)
    header_h = row_h * 2 if has_units else row_h * 1.15
    table_top = y

    # ---- Header band: solid dark fill behind the whole header row(s) ----
    cmds += [" ".join(f"{c:.3f}" for c in PDF_HEADER_BG) + " rg",
             f"{x0:.1f} {table_top - header_h:.1f} {table_w:.1f} {header_h:.1f} re f"]

    # Header text row 1: bold white column names.
    cx = x0
    cmds.append("BT")
    cmds.append(f"/F2 {header_font} Tf")
    cmds.append(" ".join(f"{c:.3f}" for c in PDF_HEADER_TEXT) + " rg")
    name_y = table_top - (header_h * 0.38 if has_units else header_h * 0.62)
    for htext, w in zip(headers, col_widths_pt):
        fitted = _pdf_fit_text(htext, w, header_font, bold=True)
        cmds.append(f"1 0 0 1 {cx + 4:.1f} {name_y:.1f} Tm")
        cmds.append(f"({_pdf_escape(fitted)}) Tj")
        cx += w
    cmds.append("ET")

    # Header text row 2: pale unit sub-labels, directly under the name.
    if has_units:
        cx = x0
        cmds.append("BT")
        cmds.append(f"/F1 {header_font - 1} Tf")
        cmds.append(" ".join(f"{c:.3f}" for c in PDF_HEADER_SUB) + " rg")
        unit_y = table_top - header_h + (header_h * 0.28)
        for utext, w in zip(units, col_widths_pt):
            if utext:
                fitted = _pdf_fit_text(f"({utext})", w, header_font - 1)
                cmds.append(f"1 0 0 1 {cx + 4:.1f} {unit_y:.1f} Tm")
                cmds.append(f"({_pdf_escape(fitted)}) Tj")
            cx += w
        cmds.append("ET")

    y -= header_h
    header_bottom = y

    # ---- Data rows: zebra-striped (or alarm-tinted) fills + gridded text ----
    row_tops = []
    for i, row in enumerate(rows):
        row_tops.append(y)
        row_bottom = y - row_h
        color = row_colors[i] if row_colors and i < len(row_colors) else None
        if color:
            r, g, b = color
        elif i % 2 == 1:
            r, g, b = PDF_ZEBRA_BG
        else:
            r, g, b = None, None, None
        if r is not None:
            cmds.append(f"{r:.3f} {g:.3f} {b:.3f} rg")
            cmds.append(f"{x0:.1f} {row_bottom:.1f} {table_w:.1f} {row_h:.1f} re f")
        cx = x0
        cmds.append("BT")
        cmds.append(f"/F1 {row_font} Tf")
        cmds.append(" ".join(f"{c:.3f}" for c in PDF_ROW_TEXT) + " rg")
        cell_y = row_bottom + row_h * 0.32
        for cell, w in zip(row, col_widths_pt):
            text = _pdf_fit_text(cell, w, row_font)
            cmds.append(f"1 0 0 1 {cx + 4:.1f} {cell_y:.1f} Tm")
            cmds.append(f"({_pdf_escape(text)}) Tj")
            cx += w
        cmds.append("ET")
        y = row_bottom

    table_bottom = y

    # ---- Full grid: thin lines between every row/column + solid outer border ----
    if grid_lines:
        cmds.append(" ".join(f"{c:.3f}" for c in PDF_GRID_LINE) + " RG")
        cmds.append("0.5 w")
        for rt in row_tops[1:]:
            cmds.append(f"{x0:.1f} {rt:.1f} m {x0 + table_w:.1f} {rt:.1f} l S")
        cx = x0
        for w in col_widths_pt[:-1]:
            cx += w
            cmds.append(f"{cx:.1f} {table_top:.1f} m {cx:.1f} {table_bottom:.1f} l S")
        cmds.append(" ".join(f"{c:.3f}" for c in PDF_OUTER_BORDER) + " RG")
        cmds.append("1.1 w")
        cmds.append(f"{x0:.1f} {table_bottom:.1f} {table_w:.1f} {(table_top - table_bottom):.1f} re S")
        cmds.append(f"{x0:.1f} {header_bottom:.1f} m {x0 + table_w:.1f} {header_bottom:.1f} l S")

    if footer_left:
        cmds.extend(_pdf_footer_cmds(page_w, footer_left, page_num, page_count, side_margin))

    return "\n".join(cmds).encode("latin-1", errors="replace")


def _pdf_line_chart_stream(title_lines, series_list, page_w=612, page_h=792,
                            x_tick_labels=None, footer_left=None,
                            page_num=None, page_count=None,
                            show_pv=True, show_high=True, show_low=True):
    """
    series_list: list of {"label", "unit", "color": (r,g,b) 0..1,
                           "points": [(x_norm 0..1, value_or_None), ...],
                           "low": setpoint_or_None, "high": setpoint_or_None,
                           "y_min": manual_override_or_None,
                           "y_max": manual_override_or_None}
    x_tick_labels: optional list of (x_norm 0..1, "HH:MM:SS") shown along
    the bottom axis.
    ALL series are drawn on ONE shared chart area (each keeps its own
    min/max scale, like a multi-axis trend chart) instead of separate
    stacked mini-charts - a legend at the top shows which colour is
    which parameter and its current value/range. show_pv/show_high/
    show_low gate the PV line / High setpoint / Low setpoint for every
    series at once, matching the Trends screen's checkboxes.
    """
    cmds = ["BT", "/F1 11 Tf", f"1 0 0 1 30 {page_h - 30} Tm", "13 TL"]
    for i, ln in enumerate(title_lines):
        if i > 0:
            cmds.append("T*")
        cmds.append(f"({_pdf_escape(ln)}) Tj")
    cmds.append("ET")

    margin_x = 46
    right_margin = 92
    legend_y = page_h - 30 - 13 * len(title_lines) - 14
    chart_top = legend_y - 16
    bottom_area = 36
    chart_bottom = bottom_area
    chart_w = page_w - margin_x - right_margin

    cmds.append("0.35 0.35 0.35 RG")
    cmds.append("0.6 w")
    cmds.append(f"{margin_x:.1f} {chart_bottom:.1f} {chart_w:.1f} {chart_top - chart_bottom:.1f} re S")

    if x_tick_labels:
        for x_norm, xlabel in x_tick_labels:
            px = margin_x + x_norm * chart_w
            cmds.append("0.85 0.85 0.85 RG")
            cmds.append("0.3 w")
            cmds.append(f"{px:.1f} {chart_bottom:.1f} m {px:.1f} {chart_top:.1f} l S")
            cmds.append("BT")
            cmds.append("/F1 6.5 Tf")
            cmds.append("0.4 0.4 0.4 rg")
            cmds.append(f"1 0 0 1 {px - 14:.1f} {chart_bottom - 10:.1f} Tm")
            cmds.append(f"({_pdf_escape(xlabel)}) Tj")
            cmds.append("ET")

    legend_x = margin_x
    for s in series_list:
        r, g, b = s.get("color", (0.1, 0.1, 0.1))

        vals = [v for (_, v) in s["points"] if v is not None]
        auto_min = min(vals) if vals else 0.0
        auto_max = max(vals) if vals else 1.0
        if s.get("low") is not None:
            auto_min = min(auto_min, s["low"])
        if s.get("high") is not None:
            auto_max = max(auto_max, s["high"])
        vmin = s.get("y_min") if s.get("y_min") is not None else auto_min
        vmax = s.get("y_max") if s.get("y_max") is not None else auto_max
        if vmin == vmax:
            vmin -= 1
            vmax += 1
        pad = (vmax - vmin) * 0.08
        vmin -= pad
        vmax += pad

        def to_xy(x_norm, val, _vmin=vmin, _vmax=vmax):
            px = margin_x + x_norm * chart_w
            py = (chart_bottom + ((val - _vmin) / (_vmax - _vmin)) * (chart_top - chart_bottom)
                  if _vmax > _vmin else chart_bottom)
            return px, py

        if show_low and s.get("low") is not None:
            low_val = s["low"]
            _, py = to_xy(0, low_val)
            cmds.append("0.85 0.65 0.05 RG")
            cmds.append("[3 2] 0 d")
            cmds.append("0.7 w")
            cmds.append(f"{margin_x:.1f} {py:.1f} m {margin_x + chart_w:.1f} {py:.1f} l S")
            cmds.append("[] 0 d")
            low_label = f"{s['label']} Low SP: {low_val:.1f} {s.get('unit', '')}"
            cmds.append("BT")
            cmds.append("/F1 6.5 Tf")
            cmds.append("0.85 0.65 0.05 rg")
            cmds.append(f"1 0 0 1 {margin_x + 3:.1f} {py + 2:.1f} Tm")
            cmds.append(f"({_pdf_escape(low_label)}) Tj")
            cmds.append("ET")
        if show_high and s.get("high") is not None:
            high_val = s["high"]
            _, py = to_xy(0, high_val)
            cmds.append("0.85 0.15 0.15 RG")
            cmds.append("[3 2] 0 d")
            cmds.append("0.7 w")
            cmds.append(f"{margin_x:.1f} {py:.1f} m {margin_x + chart_w:.1f} {py:.1f} l S")
            cmds.append("[] 0 d")
            high_label = f"{s['label']} High SP: {high_val:.1f} {s.get('unit', '')}"
            cmds.append("BT")
            cmds.append("/F1 6.5 Tf")
            cmds.append("0.85 0.15 0.15 rg")
            cmds.append(f"1 0 0 1 {margin_x + 3:.1f} {py - 7:.1f} Tm")
            cmds.append(f"({_pdf_escape(high_label)}) Tj")
            cmds.append("ET")

        if show_pv:
            cmds.append(f"{r} {g} {b} RG")
            cmds.append("1.2 w")
            started = False
            for x_norm, val in s["points"]:
                if val is None:
                    started = False
                    continue
                px, py = to_xy(x_norm, val)
                cmds.append(f"{px:.2f} {py:.2f} {'l' if started else 'm'}")
                started = True
            cmds.append("S")

        scale_note = " (manual)" if (s.get("y_min") is not None or s.get("y_max") is not None) else ""
        leg = (f"{s['label']} ({s.get('unit', '')})"
               + (f" now={vals[-1]:.1f}" if vals else " no data")
               + f" [{vmin:.1f}-{vmax:.1f}{scale_note}]")
        cmds.append("BT")
        cmds.append("/F1 8 Tf")
        cmds.append(f"{r} {g} {b} rg")
        cmds.append(f"1 0 0 1 {legend_x:.1f} {legend_y:.1f} Tm")
        cmds.append(f"({_pdf_escape(leg)}) Tj")
        cmds.append("ET")
        legend_x += len(leg) * 8 * 0.56 + 18

    if footer_left:
        cmds.extend(_pdf_footer_cmds(page_w, footer_left, page_num, page_count))

    return "\n".join(cmds).encode("latin-1", errors="replace")


def _pdf_build(pages_content_bytes, page_w=612, page_h=792):
    """pages_content_bytes: list of ready-made PDF content-stream bytes, one per page."""
    font_obj = 3
    font_bold_obj = 4
    next_num = 5
    page_obj_nums, content_obj_nums = [], []
    for _ in pages_content_bytes:
        page_obj_nums.append(next_num); next_num += 1
        content_obj_nums.append(next_num); next_num += 1

    body = bytearray()
    offsets = {}
    body += b"%PDF-1.4\n"

    def add_obj(num, content_bytes):
        offsets[num] = len(body)
        body.extend(f"{num} 0 obj\n".encode("latin-1"))
        body.extend(content_bytes)
        body.extend(b"\nendobj\n")

    add_obj(1, b"<< /Type /Catalog /Pages 2 0 R >>")
    kids_str = " ".join(f"{n} 0 R" for n in page_obj_nums)
    add_obj(2, f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_obj_nums)} >>"
             .encode("latin-1"))
    add_obj(font_obj, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    add_obj(font_bold_obj, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    for page_num, content_num, content in zip(page_obj_nums, content_obj_nums, pages_content_bytes):
        page_dict = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_w} {page_h}] "
                      f"/Resources << /Font << /F1 {font_obj} 0 R /F2 {font_bold_obj} 0 R >> >> "
                      f"/Contents {content_num} 0 R >>").encode("latin-1")
        add_obj(page_num, page_dict)
        stream_obj = (f"<< /Length {len(content)} >>\nstream\n".encode("latin-1")
                      + content + b"\nendstream")
        add_obj(content_num, stream_obj)

    xref_offset = len(body)
    max_obj = max(offsets.keys())
    body += f"xref\n0 {max_obj + 1}\n".encode("latin-1")
    body += b"0000000000 65535 f \n"
    for i in range(1, max_obj + 1):
        body += f"{offsets.get(i, 0):010d} 00000 n \n".encode("latin-1")
    body += (f"trailer\n<< /Size {max_obj + 1} /Root 1 0 R >>\n"
              f"startxref\n{xref_offset}\n%%EOF").encode("latin-1")
    return bytes(body)


def export_table_to_pdf(filepath, title, info_lines, headers, col_widths, rows,
                         units=None, row_colors=None, orientation="portrait",
                         rows_per_page=None, title_font_size=15, grid_lines=True,
                         footer_left="HMI Panel - Modbus TCP Data Logger"):
    """
    A stylish, table-based report: bold navy title with a blue accent
    bar, a soft metadata panel (info_lines: a string or list of
    strings, e.g. connection/filter/generated/row-count lines) on page
    1 only, and a fully gridded data table - shaded header band with
    white bold column names + pale unit sub-labels, light zebra
    striping on alternate rows, thin borders around every cell, and a
    "Page N of M" footer - repeated on every page so the report reads
    cleanly however many pages it runs to. Data rows can each carry
    their own background colour (used to flag alarm rows), which
    overrides the zebra striping for that row. col_widths are in
    POINTS. No external dependencies.
    """
    page_w, page_h = PAGE_SIZES.get(orientation, PAGE_SIZES["portrait"])
    units = units or [""] * len(headers)
    if isinstance(info_lines, str):
        info_lines = [info_lines] if info_lines else []
    info_lines = list(info_lines) + [
        f"Report generated: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        f"     Rows logged: {len(rows)}"
    ]

    row_h = 8.2 + 8.5
    header_h = row_h * (2 if any(units) else 1.15)
    if rows_per_page is not None:
        first_capacity = cont_capacity = rows_per_page
    else:
        box_h = len(info_lines) * 12.5 + 12
        first_used = 44 + title_font_size + 6 + 14 + box_h + 14 + header_h + 40
        first_capacity = max(5, int((page_h - first_used) / row_h))
        cont_used = 44 + header_h + 40
        cont_capacity = max(5, int((page_h - cont_used) / row_h))

    row_chunks = []
    if rows:
        idx = 0
        row_chunks.append(rows[idx:idx + first_capacity])
        idx += first_capacity
        while idx < len(rows):
            row_chunks.append(rows[idx:idx + cont_capacity])
            idx += cont_capacity
    else:
        row_chunks = [[]]
    page_count = len(row_chunks)

    pages = []
    idx = 0
    for pi, chunk in enumerate(row_chunks, start=1):
        chunk_colors = row_colors[idx:idx + len(chunk)] if (row_colors and chunk) else None
        idx += len(chunk)
        display_rows = chunk if chunk else [["(no rows to report)"] + [""] * (len(headers) - 1)]
        pages.append(_pdf_table_page(
            page_w, page_h, title, info_lines, headers, units, col_widths, display_rows,
            row_colors=chunk_colors, title_font_size=title_font_size,
            grid_lines=grid_lines, first_page=(pi == 1),
            footer_left=footer_left, page_num=pi, page_count=page_count))

    pdf_bytes = _pdf_build(pages, page_w, page_h)
    with open(filepath, "wb") as f:
        f.write(pdf_bytes)


def export_trend_chart_pdf(filepath, display_name, points, setpoints=None, y_limits=None,
                            orientation="landscape", rows_per_page=60, param_labels=None,
                            show_pv=True, show_high=True, show_low=True):
    """
    points: list of (datetime, temp_or_None, rh_or_None, dp_or_None), oldest first.
    setpoints: optional {"temp": (low, high), "rh": (low, high), "dp": (low, high)} -
    the device's live Low/High values, drawn as dashed reference lines.
    y_limits: optional {"temp": (y_min, y_max), ...} - a manual chart-scale
    override set on the Trends screen (independent of the device setpoints).
    param_labels: optional {"temp": (name, unit), "rh": (...), "dp": (...)} -
    that display's own configured screen-label names/units.
    show_pv/show_high/show_low: mirrors the Trends screen's checkboxes -
    hides that line type for ALL THREE parameters at once when False.
    Page 1: ONE combined vector line chart (TEMP/RH/DP overlaid, each on
    its own scale) with a time axis and a colour-coded legend. Following
    pages: the raw data table.
    """
    if not points:
        raise ValueError("No trend data to export yet.")
    setpoints = setpoints or {}
    y_limits = y_limits or {}
    param_labels = param_labels or {}
    page_w, page_h = PAGE_SIZES.get(orientation, PAGE_SIZES["landscape"])
    t0, t1 = points[0][0], points[-1][0]
    span = (t1 - t0).total_seconds() or 1.0

    def series_for(idx, default_label, default_unit, color, sp_key):
        pts = [(((ts - t0).total_seconds() / span), (temp, rh, dp)[idx])
               for (ts, temp, rh, dp) in points]
        low, high = setpoints.get(sp_key, (None, None))
        y_min, y_max = y_limits.get(sp_key, (None, None))
        label, unit = param_labels.get(sp_key, (default_label, default_unit))
        return {"label": label, "unit": unit, "color": color, "points": pts,
                "low": low, "high": high, "y_min": y_min, "y_max": y_max}

    series_list = [
        series_for(0, "TEMPERATURE", "\u00b0C", (0.95, 0.55, 0.15), "temp"),
        series_for(1, "HUMIDITY", "%RH", (0.20, 0.60, 0.95), "rh"),
        series_for(2, "DEW POINT", "\u00b0C", (0.35, 0.80, 0.40), "dp"),
    ]
    title_lines = [
        f"HMI Panel - Trend Report - {display_name}",
        f"From {t0.strftime('%Y-%m-%d %H:%M:%S')}  to  {t1.strftime('%Y-%m-%d %H:%M:%S')}   "
        f"({len(points)} samples)   (dashed = Low/High setpoint)",
    ]
    # A handful of evenly-spaced timestamp ticks along the X axis.
    n_ticks = 6
    x_tick_labels = []
    for k in range(n_ticks + 1):
        x_norm = k / n_ticks
        ts = t0 + datetime.timedelta(seconds=x_norm * span)
        x_tick_labels.append((x_norm, ts.strftime("%H:%M:%S")))

    headers = ["SL", "Date", "Time", series_list[0]["label"], series_list[1]["label"],
               series_list[2]["label"]]
    units_row = ["", "", "", series_list[0]["unit"], series_list[1]["unit"], series_list[2]["unit"]]
    widths = [30, 62, 48, 70, 70, 70]
    table_rows = []
    for i, (ts, temp, rh, dp) in enumerate(points, start=1):
        table_rows.append([i, ts.strftime("%Y-%m-%d"), ts.strftime("%H:%M:%S"),
                            "" if temp is None else f"{temp:.1f}",
                            "" if rh is None else f"{rh:.1f}",
                            "" if dp is None else f"{dp:.1f}"])
    info_lines = [f"Trend data - {display_name}",
                  f"From {t0.strftime('%Y-%m-%d %H:%M:%S')} to {t1.strftime('%Y-%m-%d %H:%M:%S')}"]
    row_h = 8.2 + 8.5
    header_h = row_h * 2
    box_h = len(info_lines) * 12.5 + 12
    first_used = 44 + 15 + 6 + 14 + box_h + 14 + header_h + 40
    first_capacity = max(5, int((page_h - first_used) / row_h))
    cont_used = 44 + header_h + 40
    cont_capacity = max(5, int((page_h - cont_used) / row_h))

    row_chunks = []
    if table_rows:
        idx = 0
        row_chunks.append(table_rows[idx:idx + first_capacity])
        idx += first_capacity
        while idx < len(table_rows):
            row_chunks.append(table_rows[idx:idx + cont_capacity])
            idx += cont_capacity
    page_count = 1 + len(row_chunks)   # chart page + data pages
    footer_left = "HMI Panel - Modbus TCP Data Logger"

    pages = [_pdf_line_chart_stream(title_lines, series_list, page_w, page_h, x_tick_labels,
                                     footer_left=footer_left, page_num=1, page_count=page_count,
                                     show_pv=show_pv, show_high=show_high, show_low=show_low)]
    for pi, chunk in enumerate(row_chunks, start=2):
        pages.append(_pdf_table_page(page_w, page_h, "HMI Panel - Trend Data", info_lines,
                                      headers, units_row, widths, chunk, title_font_size=15,
                                      footer_left=footer_left,
                                      first_page=(pi == 2), page_num=pi, page_count=page_count))

    pdf_bytes = _pdf_build(pages, page_w, page_h)
    with open(filepath, "wb") as f:
        f.write(pdf_bytes)


# =======================================================================
# Central Alarm Manager - one shared instance for all 12 displays.
#
# ACTIVE ALARMS (self.occurrences) holds ONLY alarms that are truly
# live right now - the reading is connected AND out of limits. An
# occurrence leaves this dict the moment it is CLOSED, which happens
# one of two ways:
#   1. NORMAL       - the reading came back within limits while the
#                      display stayed connected (clear_alarm()).
#   2. DISCONNECTED - the display dropped offline while this alarm was
#                      still active (disconnect_alarms_for_display()).
#                      The disconnect date/time is written into the
#                      same "ack date/time" fields the Event Log shows,
#                      and the status is stamped "DISCONNECTED".
# Either way, once closed the occurrence moves to self.closed_log and
# is what the EVENT LOG pane shows - EVENT LOG NEVER shows a still-live
# alarm (acknowledged or not); live alarms belong only on the ACTIVE
# ALARMS pane, exactly as on a real SCADA alarm banner.
#
# Thread-safety: all public methods are only ever called from the Tk
# main thread, but a lock is kept anyway since the beep worker thread
# reads state too.
# =======================================================================


# =======================================================================
# PanelDatabase - a local SQLite file that gives the software real,
# permanent storage for its history (Event Log alarms, Audit Trail
# entries, Trend samples) instead of only living in RAM:
#   - Nothing is lost on restart any more - the Event Log, Audit Trail
#     and Trend history are reloaded from disk the moment the software
#     opens.
#   - Every write (INSERT) happens on its own background thread through
#     a queue, so saving a record never blocks the UI thread or the
#     Modbus polling loop - screen switching and live readings stay
#     smooth no matter how much history has piled up.
#   - Indexed columns (date, display, category) make filtered lookups
#     fast even after months of continuous logging, instead of
#     re-scanning a giant Python list every time a filter changes.
# Uses only Python's built-in sqlite3 - no extra install required.
# =======================================================================
class PanelDatabase:
    def __init__(self, path):
        self.path = path
        self._write_q = queue.Queue()
        self._stop_evt = threading.Event()
        self._ready_evt = threading.Event()
        self.ok = True
        self.error = None
        try:
            # One connection used only for (occasional, small) reads
            # from the main thread - separate from the writer thread's
            # own connection, which is the safe way to use SQLite
            # across threads.
            self._read_conn = sqlite3.connect(path, check_same_thread=False, timeout=5)
            self._read_conn.execute("PRAGMA journal_mode=WAL")
            self._create_schema(self._read_conn)
            self._read_conn.commit()
        except Exception as e:
            # A database problem (disk full, locked file, permissions,
            # etc.) must NEVER stop the HMI Panel from opening - fall
            # back to RAM-only history for this session and keep going.
            traceback.print_exc()
            self.ok = False
            self.error = str(e)
            self._read_conn = None

        self._writer_thread = threading.Thread(target=self._writer_loop, daemon=True)
        self._writer_thread.start()

    @staticmethod
    def _create_schema(conn):
        conn.execute("""
            CREATE TABLE IF NOT EXISTS alarm_events (
                occ_id INTEGER PRIMARY KEY,
                alarm_id TEXT, display TEXT, param TEXT, kind TEXT,
                setpoint_text TEXT,
                raised_date TEXT, raised_time TEXT,
                pv_raise TEXT, last_pv TEXT,
                acked INTEGER, ack_date TEXT, ack_time TEXT, pv_ack TEXT,
                cleared_date TEXT, cleared_time TEXT, close_reason TEXT
            )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alarm_date ON alarm_events(raised_date)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alarm_display ON alarm_events(display)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY,
                date TEXT, time TEXT, category TEXT, display TEXT,
                action TEXT, details TEXT
            )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_date ON audit_log(date)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_category ON audit_log(category)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS trend_samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                display TEXT, ts TEXT,
                temp REAL, rh REAL, dp REAL
            )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_trend_display_ts ON trend_samples(display, ts)")

    # ------------------------------------------------------------------
    # Background writer: drains whatever's queued, commits once per
    # batch (not once per row) so bursts of activity - e.g. Ack All on
    # a big alarm storm - stay fast, then sleeps until more work shows
    # up. Runs for the life of the process; stop() lets it flush and
    # exit cleanly on the way out.
    # ------------------------------------------------------------------
    def _writer_loop(self):
        if not self.ok:
            return
        try:
            conn = sqlite3.connect(self.path, check_same_thread=False, timeout=5)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
        except Exception:
            traceback.print_exc()
            return
        self._ready_evt.set()
        while True:
            try:
                item = self._write_q.get(timeout=0.5)
            except queue.Empty:
                if self._stop_evt.is_set():
                    break
                continue
            batch = [item]
            try:
                while len(batch) < 200:
                    batch.append(self._write_q.get_nowait())
            except queue.Empty:
                pass
            try:
                for sql, params in batch:
                    conn.execute(sql, params)
                conn.commit()
            except Exception:
                traceback.print_exc()
            if self._stop_evt.is_set() and self._write_q.empty():
                break
        try:
            conn.close()
        except Exception:
            pass

    def _enqueue(self, sql, params):
        if self.ok:
            self._write_q.put((sql, params))

    # ---- writes (fire-and-forget, never blocks the caller) ----------
    def insert_alarm_event(self, occ):
        self._enqueue(
            "INSERT OR REPLACE INTO alarm_events (occ_id, alarm_id, display, param, kind, "
            "setpoint_text, raised_date, raised_time, pv_raise, last_pv, acked, ack_date, "
            "ack_time, pv_ack, cleared_date, cleared_time, close_reason) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (occ["occ_id"], occ["alarm_id"], occ["display"], occ["param"], occ["kind"],
             occ.get("setpoint_text", ""), occ["raised_date"], occ["raised_time"],
             occ.get("pv_raise", ""), occ.get("last_pv", ""), int(occ.get("acked", False)),
             occ.get("ack_date", ""), occ.get("ack_time", ""), occ.get("pv_ack", ""),
             occ.get("cleared_date", ""), occ.get("cleared_time", ""),
             occ.get("close_reason", "")))

    def insert_audit(self, entry):
        self._enqueue(
            "INSERT OR REPLACE INTO audit_log (id, date, time, category, display, action, details) "
            "VALUES (?,?,?,?,?,?,?)",
            (entry["id"], entry["date"], entry["time"], entry["category"],
             entry["display"], entry["action"], entry.get("details", "")))

    def insert_trend_sample(self, display, ts, temp, rh, dp):
        self._enqueue(
            "INSERT INTO trend_samples (display, ts, temp, rh, dp) VALUES (?,?,?,?,?)",
            (display, ts.strftime("%Y-%m-%d %H:%M:%S"), temp, rh, dp))

    # ---- reads (small, synchronous, only used at startup / on demand) ----
    def fetch_recent_alarm_events(self, limit=2000):
        if not self.ok:
            return []
        try:
            cur = self._read_conn.execute(
                "SELECT occ_id, alarm_id, display, param, kind, setpoint_text, raised_date, "
                "raised_time, pv_raise, last_pv, acked, ack_date, ack_time, pv_ack, "
                "cleared_date, cleared_time, close_reason FROM alarm_events "
                "ORDER BY occ_id DESC LIMIT ?", (limit,))
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            rows.reverse()
            for r in rows:
                r["acked"] = bool(r["acked"])
                r["cleared"] = True
                r["cleared_dt"] = None
                r["suffix"] = r["alarm_id"].split(":", 1)[0] if r.get("alarm_id") else ""
            return rows
        except Exception:
            traceback.print_exc()
            return []

    def fetch_recent_audit_entries(self, limit=2000):
        if not self.ok:
            return []
        try:
            cur = self._read_conn.execute(
                "SELECT id, date, time, category, display, action, details FROM audit_log "
                "ORDER BY id DESC LIMIT ?", (limit,))
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            rows.reverse()
            return rows
        except Exception:
            traceback.print_exc()
            return []

    def max_alarm_occ_id(self):
        if not self.ok:
            return 0
        try:
            cur = self._read_conn.execute("SELECT MAX(occ_id) FROM alarm_events")
            v = cur.fetchone()[0]
            return int(v) if v else 0
        except Exception:
            return 0

    def max_audit_id(self):
        if not self.ok:
            return 0
        try:
            cur = self._read_conn.execute("SELECT MAX(id) FROM audit_log")
            v = cur.fetchone()[0]
            return int(v) if v else 0
        except Exception:
            return 0

    def fetch_trend_range(self, display, dt_from, dt_to, target_points=1500):
        """Historical TEMP/RH/DP for one display between two datetimes,
        downsampled to roughly target_points so a multi-day chart stays
        fast to draw and easy to read (fine detail is unnecessary once a
        chart is showing days of data). Opens its own short-lived
        connection so it's always safe to call from a background thread
        - never call this from the UI thread directly for a large range.
        Returns a list of (datetime, temp, rh, dp) tuples, oldest first.
        """
        if not self.ok:
            return []
        try:
            conn = sqlite3.connect(self.path, check_same_thread=False, timeout=5)
            fs = dt_from.strftime("%Y-%m-%d %H:%M:%S")
            ts = dt_to.strftime("%Y-%m-%d %H:%M:%S")
            span_seconds = max(1, (dt_to - dt_from).total_seconds())
            bucket = max(TREND_SAMPLE_SECONDS, int(span_seconds / max(1, target_points)))
            cur = conn.execute(
                "SELECT MIN(ts), AVG(temp), AVG(rh), AVG(dp) FROM trend_samples "
                "WHERE display = ? AND ts >= ? AND ts <= ? "
                "GROUP BY CAST(strftime('%s', ts) AS INTEGER) / ? "
                "ORDER BY MIN(ts)",
                (display, fs, ts, bucket))
            out = []
            for ts_s, temp, rh, dp in cur.fetchall():
                try:
                    dt = datetime.datetime.strptime(ts_s, "%Y-%m-%d %H:%M:%S")
                except Exception:
                    continue
                out.append((dt, temp, rh, dp))
            conn.close()
            return out
        except Exception:
            traceback.print_exc()
            return []

    def close(self):
        self._stop_evt.set()
        try:
            self._writer_thread.join(timeout=2.0)
        except Exception:
            pass
        try:
            if self._read_conn:
                self._read_conn.close()
        except Exception:
            pass


class AlarmManager:
    # Hard cap on the Event Log so memory usage stays bounded no matter
    # how long the software runs continuously - oldest entries are
    # trimmed once this is hit. 20,000 closed alarms is far more than
    # any realistic multi-month deployment would need on screen/in a
    # PDF export at once.
    MAX_CLOSED_LOG = 20000

    def __init__(self, root, db=None):
        self.root = root
        self.db = db
        self._lock = threading.Lock()
        self.occurrences = {}   # alarm_id -> occurrence dict (still LIVE)
        self.closed_log = []    # occurrences that have been closed (oldest first)
        self._occ_counter = itertools.count(1)

    def load_from_db(self):
        """Call once at startup, after construction: restores the Event
        Log from the database so alarm history survives a restart, and
        resumes the occurrence-id counter above the highest saved id so
        new alarms never collide with old ones."""
        if self.db is None or not self.db.ok:
            return
        with self._lock:
            self.closed_log = self.db.fetch_recent_alarm_events(self.MAX_CLOSED_LOG)
            max_id = self.db.max_alarm_occ_id()
            if max_id:
                self._occ_counter = itertools.count(max_id + 1)

    @staticmethod
    def _now():
        n = datetime.datetime.now()
        return n.strftime("%Y-%m-%d"), n.strftime("%H:%M:%S"), n

    # ------------------------------------------------------------------
    # Called every read cycle while a condition is true - creates a new
    # occurrence (and beeps) the FIRST time, and just refreshes the
    # "last known PV" on every call after that while it stays active.
    # ------------------------------------------------------------------
    def raise_alarm(self, alarm_id, display, param, kind, pv_text, setpoint_text):
        is_new = False
        with self._lock:
            occ = self.occurrences.get(alarm_id)
            if occ is not None:
                occ["last_pv"] = pv_text
                occ["setpoint_text"] = setpoint_text
                return
            date_s, time_s, dt = self._now()
            occ = {
                "occ_id": next(self._occ_counter),
                "alarm_id": alarm_id,
                "suffix": alarm_id.split(":", 1)[0],   # e.g. "display3"
                "display": display,
                "param": param,
                "kind": kind,            # "HIGH" / "LOW"
                "setpoint_text": setpoint_text,
                "raised_date": date_s,
                "raised_time": time_s,
                "raised_dt": dt,
                "pv_raise": pv_text,     # PV value at the moment it was raised
                "last_pv": pv_text,      # keeps refreshing while active/connected
                "acked": False,
                "ack_date": "",
                "ack_time": "",
                "pv_ack": "",            # PV value at ack (or at disconnect - see below)
                "cleared": False,
                "cleared_date": "",
                "cleared_time": "",
                "cleared_dt": None,
                "close_reason": "",      # "NORMAL" or "DISCONNECTED" once closed
            }
            self.occurrences[alarm_id] = occ
            is_new = True
        if is_new:
            self.trigger_beep()

    # ------------------------------------------------------------------
    # Genuine return-to-normal ONLY - the reading came back within
    # limits while the display stayed connected. Moves the occurrence
    # out of Active Alarms and into the Event Log with duration.
    # ------------------------------------------------------------------
    def clear_alarm(self, alarm_id):
        with self._lock:
            occ = self.occurrences.pop(alarm_id, None)
            if occ is None:
                return
            date_s, time_s, dt = self._now()
            occ["cleared"] = True
            occ["cleared_date"] = date_s
            occ["cleared_time"] = time_s
            occ["cleared_dt"] = dt
            occ["close_reason"] = "NORMAL"
            self.closed_log.append(occ)
            if len(self.closed_log) > self.MAX_CLOSED_LOG:
                del self.closed_log[:len(self.closed_log) - self.MAX_CLOSED_LOG]
        if self.db is not None:
            self.db.insert_alarm_event(occ)

    # ------------------------------------------------------------------
    # The display itself went offline (manual Disconnect / Disconnect
    # All, or the connection was lost) while one or more of its alarms
    # were still active. Those alarms must NOT keep sitting in the
    # Active Alarms screen showing a display that is no longer even
    # connected - close them out immediately with status "DISCONNECTED"
    # and the disconnect timestamp, and move them to the Event Log.
    # ------------------------------------------------------------------
    def disconnect_alarms_for_display(self, suffix):
        with self._lock:
            ids_to_close = [aid for aid, occ in self.occurrences.items()
                             if occ.get("suffix") == suffix]
            if not ids_to_close:
                return
            date_s, time_s, dt = self._now()
            closed_occs = []
            for aid in ids_to_close:
                occ = self.occurrences.pop(aid)
                occ["cleared"] = True
                occ["cleared_date"] = date_s
                occ["cleared_time"] = time_s
                occ["cleared_dt"] = dt
                occ["close_reason"] = "DISCONNECTED"
                # Reuse the ack date/time/PV columns to show the
                # disconnect moment, exactly where requested.
                occ["ack_date"] = date_s
                occ["ack_time"] = time_s
                occ["pv_ack"] = occ["last_pv"]
                self.closed_log.append(occ)
                closed_occs.append(occ)
            if len(self.closed_log) > self.MAX_CLOSED_LOG:
                del self.closed_log[:len(self.closed_log) - self.MAX_CLOSED_LOG]
        if self.db is not None:
            for occ in closed_occs:
                self.db.insert_alarm_event(occ)

    def acknowledge(self, alarm_id):
        with self._lock:
            occ = self.occurrences.get(alarm_id)
            if occ is None or occ["acked"]:
                return
            date_s, time_s, _ = self._now()
            occ["acked"] = True
            occ["ack_date"] = date_s
            occ["ack_time"] = time_s
            occ["pv_ack"] = occ["last_pv"]

    def acknowledge_all(self):
        with self._lock:
            date_s, time_s, _ = self._now()
            for occ in self.occurrences.values():
                if not occ["acked"]:
                    occ["acked"] = True
                    occ["ack_date"] = date_s
                    occ["ack_time"] = time_s
                    occ["pv_ack"] = occ["last_pv"]

    # ---- Active Alarms pane: ONLY currently-live occurrences, whether
    # acknowledged or not - a live, acknowledged alarm stays here and
    # never moves to the Event Log until it is actually closed. ----
    def get_active_snapshot(self):
        with self._lock:
            return [dict(o) for o in self.occurrences.values()]

    # ---- Event Log pane: ONLY closed occurrences (NORMAL or
    # DISCONNECTED) - a live alarm, acknowledged or not, never appears
    # here. ----
    def get_closed_snapshot(self, limit=500):
        with self._lock:
            return [dict(o) for o in self.closed_log[-limit:]]

    def unacknowledged_count(self):
        with self._lock:
            return sum(1 for o in self.occurrences.values() if not o["acked"])

    def active_count(self):
        with self._lock:
            return len(self.occurrences)

    @staticmethod
    def format_duration(occ):
        start = occ.get("raised_dt")
        if start is None:
            return ""
        end = occ["cleared_dt"] if occ.get("cleared") else datetime.datetime.now()
        secs = max(0, int((end - start).total_seconds()))
        h, rem = divmod(secs, 3600)
        m, s = divmod(rem, 60)
        return f"{h:02d}:{m:02d}:{s:02d}"

    @staticmethod
    def status_text(occ):
        if occ.get("cleared"):
            return occ.get("close_reason") or "NORMAL"
        return "ACTIVE - ACKED" if occ.get("acked") else "ACTIVE - UNACK"

    # ------------------------------------------------------------------
    # Beep for ~5 seconds on a background thread whenever a NEW alarm is
    # raised - never blocks the UI thread.
    # ------------------------------------------------------------------
    def trigger_beep(self):
        t = threading.Thread(target=self._beep_worker, daemon=True, name="alarm-beep")
        t.start()

    def _beep_worker(self):
        end_time = time.time() + 5.0
        while time.time() < end_time:
            try:
                if HAS_WINSOUND:
                    winsound.Beep(1500, 220)
                else:
                    sys.stdout.write("\a")
                    sys.stdout.flush()
                    try:
                        self.root.bell()
                    except Exception:
                        pass
                    time.sleep(0.25)
            except Exception:
                time.sleep(0.25)
            time.sleep(0.05)


# =======================================================================
# Audit Trail - a permanent, timestamped log of operator actions:
# connect/disconnect, setpoint edits (with old -> new value and the
# Modbus address written), alarm acknowledgements, and report exports.
# One shared instance for all 12 displays, exactly like AlarmManager.
# =======================================================================
class AuditTrail:
    # Same reasoning as AlarmManager.MAX_CLOSED_LOG - bound memory
    # usage for continuous, long-running operation.
    MAX_ENTRIES = 20000

    def __init__(self, db=None):
        self.db = db
        self._lock = threading.Lock()
        self.entries = []
        self._counter = itertools.count(1)

    def load_from_db(self):
        """Call once at startup, after construction: restores the Audit
        Trail from the database so it survives a restart, and resumes
        the id counter above the highest saved id."""
        if self.db is None or not self.db.ok:
            return
        with self._lock:
            self.entries = self.db.fetch_recent_audit_entries(self.MAX_ENTRIES)
            max_id = self.db.max_audit_id()
            if max_id:
                self._counter = itertools.count(max_id + 1)

    def log(self, category, display, action, details=""):
        n = datetime.datetime.now()
        with self._lock:
            entry = {
                "id": next(self._counter),
                "date": n.strftime("%Y-%m-%d"),
                "time": n.strftime("%H:%M:%S"),
                "category": category,   # CONNECTION / SETPOINT / ALARM / REPORT / SYSTEM
                "display": display,
                "action": action,
                "details": details,
            }
            self.entries.append(entry)
            if len(self.entries) > self.MAX_ENTRIES:
                del self.entries[:len(self.entries) - self.MAX_ENTRIES]
        if self.db is not None:
            self.db.insert_audit(entry)

    def get_snapshot(self, limit=2000):
        with self._lock:
            return list(self.entries[-limit:])

    def count(self):
        with self._lock:
            return len(self.entries)


# =======================================================================
# Communication Settings Dialog (per-display)
# =======================================================================
class CommSettingsDialog(tk.Toplevel):
    def __init__(self, parent, config, on_save):
        super().__init__(parent)
        self.title("Communication Configuration")
        self.configure(bg=COL_PANEL_BG)
        self.resizable(False, False)
        self.on_save = on_save
        self.grab_set()

        pad = {"padx": 8, "pady": 5}

        def label(text, row):
            tk.Label(self, text=text, bg=COL_PANEL_BG, fg=COL_WHITE,
                      font=("Segoe UI", 10)).grid(row=row, column=0, sticky="w", **pad)

        row = 0
        label("IP Address", row)
        self.ip_var = tk.StringVar(value=config["ip"])
        tk.Entry(self, textvariable=self.ip_var, width=20, font=("Segoe UI", 10)).grid(
            row=row, column=1, **pad)
        row += 1

        label("Port", row)
        self.port_var = tk.StringVar(value=str(config["port"]))
        tk.Entry(self, textvariable=self.port_var, width=20, font=("Segoe UI", 10)).grid(
            row=row, column=1, **pad)
        row += 1

        label("Slave ID", row)
        self.slave_var = tk.StringVar(value=str(config["slave_id"]))
        tk.Entry(self, textvariable=self.slave_var, width=20, font=("Segoe UI", 10)).grid(
            row=row, column=1, **pad)
        row += 1

        label("Register Type", row)
        self.regtype_var = tk.StringVar(value=config["register_type"])
        ttk.Combobox(self, textvariable=self.regtype_var, values=REGISTER_TYPES,
                     state="readonly", width=18).grid(row=row, column=1, **pad)
        row += 1

        label("Data Type / Conversion", row)
        self.datatype_var = tk.StringVar(value=config["data_type"])
        ttk.Combobox(self, textvariable=self.datatype_var, values=DATA_TYPES,
                     state="readonly", width=18).grid(row=row, column=1, **pad)
        row += 1

        label("Byte / Word Order", row)
        self.byteorder_var = tk.StringVar(value=config["byte_order"])
        ttk.Combobox(self, textvariable=self.byteorder_var, values=BYTE_ORDERS,
                     state="readonly", width=18).grid(row=row, column=1, **pad)
        row += 1

        tk.Label(self, text="Tip: after changing Register Type, update the\n"
                             "addresses in Address Mapping to match (40001../30001../00001..)",
                  bg=COL_PANEL_BG, fg="#999999", font=("Segoe UI", 8, "italic"),
                  justify="left").grid(row=row, column=0, columnspan=2, padx=8, pady=(0, 6))
        row += 1

        if not PYMODBUS_AVAILABLE:
            tk.Label(self, text="(pymodbus not installed - install it to connect to a "
                                 "real device: pip install pymodbus)",
                      bg=COL_PANEL_BG, fg="#ffaa55", font=("Segoe UI", 8, "italic")
                      ).grid(row=row, column=0, columnspan=2, **pad)
            row += 1

        btn_frame = tk.Frame(self, bg=COL_PANEL_BG)
        btn_frame.grid(row=row, column=0, columnspan=2, pady=10)
        tk.Button(btn_frame, text="Save", width=10, bg=COL_ACCENT_BLUE, fg="#ffffff", relief="flat", activebackground=COL_ACCENT_BLUE_HOVER,
                  command=self.save).pack(side="left", padx=6)
        tk.Button(btn_frame, text="Cancel", width=10, bg=COL_MENUBAR_BG, fg=COL_WHITE,
                  activebackground="#3d434c", activeforeground=COL_WHITE, relief="flat",
                  command=self.destroy).pack(
            side="left", padx=6)

    def save(self):
        try:
            port = int(self.port_var.get())
            slave = int(self.slave_var.get())
        except ValueError:
            messagebox.showerror("Invalid Input", "Port and Slave ID must be integers.")
            return
        new_conf = {
            "ip": self.ip_var.get().strip(),
            "port": port,
            "slave_id": slave,
            "register_type": self.regtype_var.get(),
            "data_type": self.datatype_var.get(),
            "byte_order": self.byteorder_var.get(),
        }
        self.on_save(new_conf)
        self.destroy()


# =======================================================================
# GLOBAL Communication Settings Dialog - applies to ALL 12 displays
# =======================================================================
class GlobalCommSettingsDialog(tk.Toplevel):
    def __init__(self, parent, apps, num_displays):
        super().__init__(parent)
        self.title(f"Global Communication Configuration - Applies to ALL {num_displays} Displays")
        self.configure(bg=COL_PANEL_BG)
        self.resizable(False, False)
        self.apps = apps
        self.num_displays = num_displays
        self.grab_set()

        pad = {"padx": 8, "pady": 5}

        tk.Label(self, text=f"These settings will be pushed to ALL {num_displays} displays "
                             f"at once.\nEach display keeps a sequential Slave ID starting "
                             f"from the value below.",
                  bg=COL_PANEL_BG, fg="#88ccff", font=("Segoe UI", 9, "italic"),
                  justify="left").grid(row=0, column=0, columnspan=2, padx=8, pady=(10, 8))

        def label(text, row):
            tk.Label(self, text=text, bg=COL_PANEL_BG, fg=COL_WHITE,
                      font=("Segoe UI", 10)).grid(row=row, column=0, sticky="w", **pad)

        # Seed the dialog with Display 1's current settings, if available
        seed = apps[0].config["connection"] if apps else {
            "ip": "192.168.1.10", "port": 502, "slave_id": 1,
            "register_type": "Holding Register", "data_type": "16-bit Unsigned",
            "byte_order": "AB CD",
        }

        row = 1
        label("IP Address (same for all displays)", row)
        self.ip_var = tk.StringVar(value=seed["ip"])
        tk.Entry(self, textvariable=self.ip_var, width=20, font=("Segoe UI", 10)).grid(
            row=row, column=1, **pad)
        row += 1

        label("Port (same for all displays)", row)
        self.port_var = tk.StringVar(value=str(seed["port"]))
        tk.Entry(self, textvariable=self.port_var, width=20, font=("Segoe UI", 10)).grid(
            row=row, column=1, **pad)
        row += 1

        label("Starting Slave ID (Display 1)", row)
        self.slave_var = tk.StringVar(value="1")
        tk.Entry(self, textvariable=self.slave_var, width=20, font=("Segoe UI", 10)).grid(
            row=row, column=1, **pad)
        row += 1

        tk.Label(self, text=f"(Display 1 = start, Display 2 = start+1, ... "
                             f"Display {num_displays} = start+{num_displays - 1})",
                  bg=COL_PANEL_BG, fg="#999999", font=("Segoe UI", 8, "italic")
                  ).grid(row=row, column=0, columnspan=2, padx=8, pady=(0, 6))
        row += 1

        label("Register Type (same for all displays)", row)
        self.regtype_var = tk.StringVar(value=seed["register_type"])
        ttk.Combobox(self, textvariable=self.regtype_var, values=REGISTER_TYPES,
                     state="readonly", width=18).grid(row=row, column=1, **pad)
        row += 1

        label("Data Type / Conversion", row)
        self.datatype_var = tk.StringVar(value=seed["data_type"])
        ttk.Combobox(self, textvariable=self.datatype_var, values=DATA_TYPES,
                     state="readonly", width=18).grid(row=row, column=1, **pad)
        row += 1

        label("Byte / Word Order", row)
        self.byteorder_var = tk.StringVar(value=seed["byte_order"])
        ttk.Combobox(self, textvariable=self.byteorder_var, values=BYTE_ORDERS,
                     state="readonly", width=18).grid(row=row, column=1, **pad)
        row += 1

        if not PYMODBUS_AVAILABLE:
            tk.Label(self, text="(pymodbus not installed - install it to connect to real "
                                 "devices: pip install pymodbus)",
                      bg=COL_PANEL_BG, fg="#ffaa55", font=("Segoe UI", 8, "italic")
                      ).grid(row=row, column=0, columnspan=2, **pad)
            row += 1

        btn_frame = tk.Frame(self, bg=COL_PANEL_BG)
        btn_frame.grid(row=row, column=0, columnspan=2, pady=12)
        tk.Button(btn_frame, text=f"Apply to All {num_displays} Displays", width=24,
                  bg=COL_ACCENT_BLUE, fg="#ffffff", relief="flat", activebackground=COL_ACCENT_BLUE_HOVER, command=self.apply_all).pack(side="left", padx=6)
        tk.Button(btn_frame, text="Cancel", width=10, bg=COL_MENUBAR_BG, fg=COL_WHITE,
                  activebackground="#3d434c", activeforeground=COL_WHITE, relief="flat",
                  command=self.destroy).pack(
            side="left", padx=6)

    def apply_all(self):
        try:
            port = int(self.port_var.get())
            start_slave = int(self.slave_var.get())
        except ValueError:
            messagebox.showerror("Invalid Input", "Port and Starting Slave ID must be integers.")
            return
        ip = self.ip_var.get().strip()
        if not ip:
            messagebox.showerror("Invalid Input", "IP Address cannot be blank.")
            return
        register_type = self.regtype_var.get()
        data_type = self.datatype_var.get()
        byte_order = self.byteorder_var.get()

        applied = 0
        for i, app in enumerate(self.apps):
            try:
                new_conf = {
                    "ip": ip,
                    "port": port,
                    "slave_id": start_slave + i,
                    "register_type": register_type,
                    "data_type": data_type,
                    "byte_order": byte_order,
                }
                app.apply_comm_settings(new_conf)
                applied += 1
            except Exception:
                traceback.print_exc()
        messagebox.showinfo("Global Settings Applied",
                             f"Communication settings applied to {applied} of "
                             f"{len(self.apps)} displays.\nSlave IDs: {start_slave} to "
                             f"{start_slave + len(self.apps) - 1}.")
        self.destroy()


# =======================================================================
# Address Mapping Dialog  (9 addresses, Modicon format, decimal points)
# =======================================================================
class AddressMappingDialog(tk.Toplevel):
    ROWS = [
        ("temp_live", "TEMP - Live Value"),
        ("temp_high", "TEMP - High Setpoint"),
        ("temp_low",  "TEMP - Low Setpoint"),
        ("rh_live",   "RH - Live Value"),
        ("rh_high",   "RH - High Setpoint"),
        ("rh_low",    "RH - Low Setpoint"),
        ("dp_live",   "DP - Live Value"),
        ("dp_high",   "DP - High Setpoint"),
        ("dp_low",    "DP - Low Setpoint"),
    ]

    def __init__(self, parent, addresses, register_type, on_save):
        super().__init__(parent)
        self.title("Address Mapping (9 Addresses - Modicon Format)")
        self.configure(bg=COL_PANEL_BG)
        self.resizable(False, False)
        self.addresses = addresses
        self.on_save = on_save
        self.grab_set()
        self.entries = {}

        base = MODICON_BASES.get(register_type, 40001)
        tk.Label(self, text=f"Register Type: {register_type}  ->  addresses start at "
                             f"{base:05d} (ModScan style)",
                  bg=COL_PANEL_BG, fg="#88ccff", font=("Segoe UI", 9, "italic")
                  ).grid(row=0, column=0, columnspan=3, pady=(8, 4))

        header = tk.Frame(self, bg=COL_PANEL_BG)
        header.grid(row=1, column=0, columnspan=3, pady=(0, 4))
        tk.Label(header, text="Parameter", width=22, anchor="w", bg=COL_PANEL_BG,
                  fg=COL_ORANGE, font=("Segoe UI", 10, "bold")).grid(row=0, column=0, padx=6)
        tk.Label(header, text="Modbus Address", width=14, bg=COL_PANEL_BG,
                  fg=COL_ORANGE, font=("Segoe UI", 10, "bold")).grid(row=0, column=1, padx=6)
        tk.Label(header, text="Decimals", width=10, bg=COL_PANEL_BG,
                  fg=COL_ORANGE, font=("Segoe UI", 10, "bold")).grid(row=0, column=2, padx=6)

        for i, (key, disp) in enumerate(self.ROWS, start=2):
            cur = self.addresses.get(key, {"address": base, "decimals": 1})
            tk.Label(self, text=disp, width=22, anchor="w", bg=COL_PANEL_BG,
                      fg=COL_WHITE, font=("Segoe UI", 9)).grid(row=i, column=0, padx=6, pady=3)

            addr_var = tk.StringVar(value=str(cur["address"]))
            tk.Entry(self, textvariable=addr_var, width=10, justify="center").grid(
                row=i, column=1, padx=6, pady=3)

            dec_var = tk.IntVar(value=cur["decimals"])
            ttk.Combobox(self, textvariable=dec_var, values=DECIMALS_OPTIONS,
                         state="readonly", width=5, justify="center").grid(
                row=i, column=2, padx=6, pady=3)

            self.entries[key] = (addr_var, dec_var)

        btn_frame = tk.Frame(self, bg=COL_PANEL_BG)
        btn_frame.grid(row=len(self.ROWS) + 2, column=0, columnspan=3, pady=12)
        tk.Button(btn_frame, text="Save", width=10, bg=COL_ACCENT_BLUE, fg="#ffffff", relief="flat", activebackground=COL_ACCENT_BLUE_HOVER,
                  command=self.save).pack(side="left", padx=6)
        tk.Button(btn_frame, text="Cancel", width=10, bg=COL_MENUBAR_BG, fg=COL_WHITE,
                  activebackground="#3d434c", activeforeground=COL_WHITE, relief="flat",
                  command=self.destroy).pack(
            side="left", padx=6)
        self._base = base

    def save(self):
        new_addresses = {}
        try:
            for key, (addr_var, dec_var) in self.entries.items():
                addr = int(addr_var.get())
                if addr < self._base:
                    messagebox.showerror(
                        "Invalid Address",
                        f"{key}: {addr} is below the base {self._base} for this "
                        f"register type. Use values like {self._base}, {self._base+1}, ...")
                    return
                new_addresses[key] = {"address": addr, "decimals": int(dec_var.get())}
        except ValueError:
            messagebox.showerror("Invalid Input", "Addresses must be whole numbers.")
            return
        self.on_save(new_addresses)
        self.destroy()


# =======================================================================
# Labels / Tags / Parameter-name Dialog
# =======================================================================
class LabelsDialog(tk.Toplevel):
    def __init__(self, parent, labels, on_save):
        super().__init__(parent)
        self.title("Screen Labels & Parameter Names")
        self.configure(bg=COL_PANEL_BG)
        self.resizable(False, False)
        self.on_save = on_save
        self.grab_set()

        fields = [
            ("title", "Title (top bar)"),
            ("ahu_tag", "Bottom-left tag"),
            ("location_tag", "Bottom-center tag"),
            ("device_id", "Bottom-right tag"),
            ("temp_name", "TEMP - display name"),
            ("temp_unit", "TEMP - unit text"),
            ("rh_name", "RH - display name"),
            ("rh_unit", "RH - unit text"),
            ("dp_name", "DP - display name"),
            ("dp_unit", "DP - unit text"),
        ]
        self.vars = {}
        for i, (key, disp) in enumerate(fields):
            tk.Label(self, text=disp, bg=COL_PANEL_BG, fg=COL_WHITE,
                      font=("Segoe UI", 9), anchor="w").grid(row=i, column=0, sticky="w",
                                                              padx=8, pady=4)
            v = tk.StringVar(value=labels.get(key, ""))
            tk.Entry(self, textvariable=v, width=24).grid(row=i, column=1, padx=8, pady=4)
            self.vars[key] = v

        btn_frame = tk.Frame(self, bg=COL_PANEL_BG)
        btn_frame.grid(row=len(fields), column=0, columnspan=2, pady=10)
        tk.Button(btn_frame, text="Save", width=10, bg=COL_ACCENT_BLUE, fg="#ffffff", relief="flat", activebackground=COL_ACCENT_BLUE_HOVER,
                  command=self.save).pack(side="left", padx=6)
        tk.Button(btn_frame, text="Cancel", width=10, bg=COL_MENUBAR_BG, fg=COL_WHITE,
                  activebackground="#3d434c", activeforeground=COL_WHITE, relief="flat",
                  command=self.destroy).pack(
            side="left", padx=6)

    def save(self):
        new_labels = {k: v.get() for k, v in self.vars.items()}
        self.on_save(new_labels)
        self.destroy()


# =======================================================================
# Main Application  (one instance = one independent display PANEL,
# embedded inside a Frame that lives in the shared full-screen window)
# =======================================================================
class HMIApp:
    def __init__(self, panel_frame, config_suffix="display1",
                 default_title_text="Sampling-1 (E)", slave_id_default=1,
                 font_scale=1.0, stagger_delay_ms=0, alarm_manager=None, audit_trail=None):
        # `panel_frame` is a Frame occupying one cell of the grid in the
        # single full-screen main window - NOT its own OS window, so
        # there is no title bar / close / minimize button for it.
        self.root = panel_frame
        self.config_file = default_config_path(config_suffix)
        self.default_title_text = default_title_text
        self.slave_id_default = slave_id_default
        self.font_scale = max(MIN_FONT_SCALE, min(MAX_FONT_SCALE, font_scale))
        self.config_suffix = config_suffix
        self.alarm_manager = alarm_manager
        self.audit_trail = audit_trail

        self.root.configure(bg=COL_BG_OUTER)

        self.config = self.load_config()
        self.client = None
        self.connected = False
        self._manual_disconnect = False
        self._last_reconnect_attempt = 0
        self.blink_state = False

        # Bumped on every explicit connect_device()/disconnect_device()
        # call. Every result the worker thread sends back is stamped
        # with the epoch that was current when that read/command
        # started - drain_queue() throws away anything that doesn't
        # match the CURRENT epoch. This is what stops an already
        # in-flight network read (which can take a couple of seconds)
        # from landing AFTER the user hit Disconnect and re-painting
        # old values back onto a panel that was just blanked.
        self._read_epoch = 0

        # Tracks the previous connected state so drain_queue() can spot
        # the exact moment this display goes from connected -> NOT
        # connected (manual disconnect, Disconnect All, or the
        # connection simply being lost) and force-close any of its
        # still-active alarms into the Event Log as "DISCONNECTED"
        # instead of leaving them sitting in the Active Alarms screen.
        self._prev_connected = False

        # Rolling trend-history buffer for the Trends screen - sampled
        # independently of the fast Modbus poll cycle (see
        # trend_sample_tick() in main()), so it doesn't depend on the
        # Report screen's logging settings at all. Each entry is
        # (datetime, temp_or_None, rh_or_None, dp_or_None).
        self.trend_history = collections.deque(maxlen=2000)

        self.value_labels = {}         # key -> tk.Label (live/high/low values)
        self.param_header_labels = {}  # param -> tk.Label (e.g. "TEMP (C)")
        self.alarm_canvases = {}       # param -> {"high": (canvas, oval_id), "low": (canvas, oval_id)}
        self.alarms = {p: {"high": False, "low": False} for p in PARAM_KEYS}
        self.last_values = {}          # key -> float or None
        self.menu_visible = False      # per-panel config menu bar auto-hide state

        # ------------------------------------------------------------
        # All Modbus network I/O (connect / read / test-read) happens on
        # a dedicated background thread for THIS panel, never on the
        # main Tkinter thread. This is what keeps the UI opening
        # instantly and staying smooth, even if this display's device
        # is unreachable and times out - with 12 panels, doing that
        # network I/O on the UI thread would freeze the whole window
        # for many seconds at startup.
        # ------------------------------------------------------------
        self._config_lock = threading.Lock()   # guards self.config / self.client
        self._value_queue = queue.Queue()      # worker thread -> UI thread
        self._cmd_queue = queue.Queue()        # UI thread -> worker thread
        self._stop_event = threading.Event()
        self._worker_thread = threading.Thread(
            target=self._worker_loop, daemon=True,
            name=f"modbus-worker-{config_suffix}")
        self._worker_thread.start()

        self.build_hover_menu()
        self.build_topbar()
        self.build_panel()
        self.blank_all_values()

        # Stagger each panel's first UI refresh slightly so 12 panels
        # don't all redraw on the exact same tick - purely cosmetic,
        # the network I/O itself is already off the UI thread.
        self.root.after(150 + stagger_delay_ms, self.drain_queue)
        self.root.after(500, self.blink_tick)

    # ------------------------------------------------------------------
    # Font-scaling helper - every font/size in this panel is derived
    # from this so nothing ever gets clipped, on any screen size.
    # ------------------------------------------------------------------
    def fs(self, base_px):
        return max(6, round(base_px * self.font_scale))

    # ------------------------------------------------------------------
    # Config load / save
    # ------------------------------------------------------------------
    def load_config(self):
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, "r") as f:
                    data = json.load(f)
                return self._merge_config(data)
            except Exception:
                traceback.print_exc()
        return make_default_config(self.default_title_text, self.slave_id_default)

    def _merge_config(self, data):
        merged = make_default_config(self.default_title_text, self.slave_id_default)
        for section in ("connection", "addresses", "labels"):
            if section in data:
                merged[section].update(data[section])
        return merged

    def save_config(self, path=None):
        target = path or self.config_file
        try:
            tmp = target + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.config, f, indent=2)
            os.replace(tmp, target)   # atomic - avoids a corrupted config file
            if path:
                messagebox.showinfo("Saved", f"Configuration saved to:\n{target}")
        except Exception as e:
            messagebox.showerror("Save Error", str(e))

    def save_config_as(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".json", filetypes=[("JSON Config", "*.json")],
            initialfile=os.path.basename(self.config_file), title="Save Configuration As")
        if path:
            self.save_config(path)

    def load_config_from_file(self):
        path = filedialog.askopenfilename(
            filetypes=[("JSON Config", "*.json")], title="Load Configuration")
        if not path:
            return
        try:
            with open(path, "r") as f:
                data = json.load(f)
            self.config = self._merge_config(data)
            self.refresh_labels()
            self.refresh_topbar()
            self.blank_all_values()
            messagebox.showinfo("Loaded", f"Configuration loaded from:\n{path}")
        except Exception as e:
            messagebox.showerror("Load Error", str(e))

    # ------------------------------------------------------------------
    # Per-panel configuration menu bar (Connection / Address / Labels /
    # Help only - the File menu lives ONCE in the shared main window).
    # Hidden by default, appears only while the mouse hovers near the
    # top of this panel - see show_menu()/hide_menu(), driven by the
    # global mouse-motion watcher set up in main().
    # ------------------------------------------------------------------
    def build_hover_menu(self):
        self.hover_strip = tk.Frame(self.root, bg=COL_HOVER_STRIP, height=max(2, self.fs(3)),
                                     cursor="hand2")
        self.hover_strip.pack(side="top", fill="x")

        menubar_h = self.fs(24)
        self.menu_bar = tk.Frame(self.root, bg=COL_MENUBAR_BG, height=menubar_h,
                                  highlightbackground=COL_PANEL_BORDER, highlightthickness=1)

        def add_menubutton(text):
            btn = tk.Menubutton(self.menu_bar, text=text, bg=COL_MENUBAR_BG,
                                 fg=COL_WHITE, font=("Segoe UI", self.fs(9), "bold"),
                                 relief="flat", padx=self.fs(6), pady=1,
                                 activebackground=COL_MENU_HOVER, activeforeground=COL_WHITE,
                                 cursor="hand2")
            btn.pack(side="left")
            m = tk.Menu(btn, tearoff=0)
            btn.config(menu=m)
            return m

        conn_menu = add_menubutton("Connection")
        conn_menu.add_command(label="Communication Configuration...",
                               command=self.open_comm_settings)
        conn_menu.add_command(label="Connect", command=self.connect_device)
        conn_menu.add_command(label="Disconnect", command=self.disconnect_device)
        conn_menu.add_separator()
        conn_menu.add_command(label="Test Read (first address)...", command=self.test_read)

        addr_menu = add_menubutton("Address")
        addr_menu.add_command(label="Address Mapping (9 Addresses)...",
                               command=self.open_address_mapping)

        label_menu = add_menubutton("Labels")
        label_menu.add_command(label="Edit Screen Labels / TEMP-RH-DP Names...",
                                command=self.open_labels_dialog)

        help_menu = add_menubutton("Help")
        help_menu.add_command(label="About", command=self.show_about)

        tk.Label(self.menu_bar, text=self.default_title_text, bg=COL_MENUBAR_BG,
                 fg=COL_MUTED, font=("Segoe UI", self.fs(7), "italic")).pack(side="right", padx=5)

        self._menubar_h = menubar_h

    def show_menu(self):
        if not self.menu_visible:
            self.menu_bar.place(in_=self.root, x=0, y=self.fs(3), relwidth=1.0,
                                 height=self._menubar_h)
            self.menu_bar.lift()
            self.menu_visible = True

    def hide_menu(self):
        if self.menu_visible:
            self.menu_bar.place_forget()
            self.menu_visible = False

    # ------------------------------------------------------------------
    # Top status bar
    # ------------------------------------------------------------------
    def build_topbar(self):
        bar = tk.Frame(self.root, bg=COL_TOPBAR_BG, height=self.fs(22))
        bar.pack(side="top", fill="x")

        self.ip_label = tk.Label(bar, text=self.ip_text(), bg=COL_TOPBAR_BG,
                                   fg=COL_MUTED, font=("Consolas", self.fs(8), "bold"))
        self.ip_label.pack(side="left", padx=7, pady=3)

        right = tk.Frame(bar, bg=COL_TOPBAR_BG)
        right.pack(side="right", padx=7, pady=3)

        self.status_text = tk.Label(right, text="DISCONNECTED", bg=COL_TOPBAR_BG,
                                      fg=COL_RED, font=("Segoe UI", self.fs(8), "bold"))
        self.status_text.pack(side="right", padx=(4, 0))

        dot_px = self.fs(12)
        self.status_canvas = tk.Canvas(right, width=dot_px, height=dot_px, bg=COL_TOPBAR_BG,
                                         highlightthickness=0)
        self.status_dot = self.status_canvas.create_oval(1, 1, dot_px - 1, dot_px - 1,
                                                            fill=COL_RED, outline="")
        self.status_canvas.pack(side="right")

        diag_bar = tk.Frame(self.root, bg="#0d1218", height=self.fs(16))
        diag_bar.pack(side="top", fill="x")
        self.diag_label = tk.Label(diag_bar, text="Diagnostics: (idle)", bg="#0d1218",
                                     fg=COL_MUTED, font=("Consolas", self.fs(7)), anchor="w")
        self.diag_label.pack(side="left", padx=6, fill="x")

    def ip_text(self):
        c = self.config["connection"]
        return f"IP: {c['ip']}   PORT: {c['port']}   SLAVE ID: {c['slave_id']}"

    def set_diag(self, text, is_error=False):
        self.diag_label.config(text=f"Diagnostics: {text}",
                                fg=COL_RED if is_error else "#7fe0a3")

    def refresh_topbar(self):
        self.ip_label.config(text=self.ip_text())
        if self.connected:
            self.status_canvas.itemconfig(self.status_dot, fill=COL_GREEN)
            self.status_text.config(text="CONNECTED", fg=COL_GREEN)
        else:
            self.status_text.config(text="DISCONNECTED")
        self.refresh_title_bar(self.connected)

    def refresh_title_bar(self, live):
        bgc = COL_TITLE_LIVE if live else COL_TITLE_NORM
        fgc = COL_WHITE
        self.title_frame.config(bg=bgc)
        self.title_label.config(bg=bgc, fg=fgc)
        self.slave_id_label.config(bg=bgc, fg=COL_MUTED if not live else "#c8f2da")

    # ------------------------------------------------------------------
    # Blink loop (500 ms) - disconnected indicator + alarm indicators
    # + alarm setpoint text blinking
    # ------------------------------------------------------------------
    def blink_tick(self):
        try:
            self.blink_state = not self.blink_state

            if not self.connected:
                color = COL_RED if self.blink_state else COL_TOPBAR_BG
                self.status_text.config(fg=color)
                self.status_canvas.itemconfig(
                    self.status_dot, fill=(COL_RED if self.blink_state else COL_TOPBAR_BG))

            for p, (live_key, high_key, low_key) in PARAM_KEYS.items():
                al = self.alarms.get(p, {"high": False, "low": False})
                canv = self.alarm_canvases.get(p)
                if canv:
                    high_canvas, high_oval = canv["high"]
                    low_canvas, low_oval = canv["low"]
                    high_dot_color = COL_RED if (al["high"] and self.blink_state) else COL_PANEL_BG
                    low_dot_color = COL_YELLOW if (al["low"] and self.blink_state) else COL_PANEL_BG
                    high_canvas.itemconfig(high_oval, fill=high_dot_color)
                    low_canvas.itemconfig(low_oval, fill=low_dot_color)

                high_lbl = self.value_labels.get(high_key)
                low_lbl = self.value_labels.get(low_key)
                if high_lbl is not None:
                    if al["high"]:
                        high_lbl.config(fg=COL_RED if self.blink_state else COL_WHITE)
                    else:
                        high_lbl.config(fg=COL_WHITE)
                if low_lbl is not None:
                    if al["low"]:
                        low_lbl.config(fg=COL_YELLOW if self.blink_state else COL_WHITE)
                    else:
                        low_lbl.config(fg=COL_WHITE)
        except Exception:
            # Never let a transient error permanently stop this display's
            # blink/status updates - log it and keep the loop alive below.
            traceback.print_exc()

        # This MUST run unconditionally, or an exception above would
        # silently stop this display's blinking forever while the rest
        # of the software kept running - always reschedule.
        self.root.after(500, self.blink_tick)

    # ------------------------------------------------------------------
    # Main display panel - LOW on the left, HIGH on the right.
    # Every size below is scaled via self.fs() so TEMP / RH / DP always
    # fit fully inside the panel, on any screen resolution.
    # ------------------------------------------------------------------
    def build_panel(self):
        outer = tk.Frame(self.root, bg=COL_BG_OUTER, padx=self.fs(3), pady=self.fs(2))
        outer.pack(fill="both", expand=True)

        card = tk.Frame(outer, bg=COL_PANEL_BG, highlightbackground=COL_PANEL_BORDER,
                          highlightthickness=1)
        card.pack(fill="both", expand=True)

        self.title_frame = tk.Frame(card, bg=COL_TITLE_NORM)
        self.title_frame.pack(fill="x")
        self.title_label = tk.Label(self.title_frame, text=self.config["labels"]["title"],
                                      bg=COL_TITLE_NORM, fg=COL_WHITE,
                                      font=("Segoe UI", self.fs(13), "bold"), pady=self.fs(4))
        self.title_label.pack(side="left", padx=(self.fs(9), 0))
        self.slave_id_label = tk.Label(
            self.title_frame, text=f"Slave ID: {self.config['connection']['slave_id']}",
            bg=COL_TITLE_NORM, fg=COL_MUTED, font=("Segoe UI", self.fs(9), "bold"))
        self.slave_id_label.pack(side="right", padx=self.fs(9))

        body = tk.Frame(card, bg=COL_PANEL_BG)
        body.pack(fill="both", expand=True, padx=self.fs(4), pady=self.fs(2))
        # column 0 = thin accent rail, 1/2/3 = LOW / LIVE / HIGH
        body.grid_columnconfigure(0, weight=0)
        for c in range(1, 4):
            body.grid_columnconfigure(c, weight=1, uniform="col")
        # 1 header row + 3 params x 3 rows (name, values, dots) + 2
        # separator rows = 12 rows actually used - configure a few
        # extra beyond that so every row that ends up used always gets
        # its fair share of height (an under-count here was starving
        # the last row of vertical space and clipping its text).
        for rr in range(16):
            body.grid_rowconfigure(rr, weight=1)

        params = ["temp", "rh", "dp"]
        r = 0
        tk.Label(body, text="LOW", bg=COL_PANEL_BG, fg=COL_MUTED,
                  font=("Segoe UI", self.fs(9), "bold"), anchor="w").grid(
            row=r, column=1, sticky="w", padx=self.fs(6), pady=(self.fs(2), 0))
        tk.Label(body, text="HIGH", bg=COL_PANEL_BG, fg=COL_MUTED,
                  font=("Segoe UI", self.fs(9), "bold"), anchor="e").grid(
            row=r, column=3, sticky="e", padx=self.fs(6), pady=(self.fs(2), 0))
        r += 1

        for idx, p in enumerate(params):
            live_key, high_key, low_key = PARAM_KEYS[p]
            name = self.config["labels"][f"{p}_name"]
            unit = self.config["labels"][f"{p}_unit"]
            accent = PARAM_ACCENT.get(p, COL_WHITE)
            block_rows = 2   # header+values row, dot row

            # Thin coloured rail on the left identifying this parameter -
            # instant visual separation between TEMP / RH / DP.
            rail = tk.Frame(body, bg=accent, width=max(2, self.fs(3)))
            rail.grid(row=r, column=0, rowspan=block_rows, sticky="ns", padx=(0, self.fs(3)))

            head = tk.Label(body, text=f"{name} {unit}", bg=COL_PANEL_BG, fg=accent,
                              font=("Segoe UI", self.fs(11), "bold"))
            head.grid(row=r, column=1, columnspan=3, pady=(self.fs(1), 0), sticky="w",
                       padx=self.fs(2))
            self.param_header_labels[p] = head
            r += 1

            low_lbl = tk.Label(body, text="", bg=COL_PANEL_BG, fg=COL_WHITE,
                                 font=("Segoe UI", self.fs(12), "bold"), anchor="w",
                                 cursor="hand2")
            low_lbl.grid(row=r, column=1, sticky="w", padx=self.fs(6))
            low_lbl.bind("<Double-Button-1>",
                         lambda e, _p=p: self.open_setpoint_editor(_p, "low"))

            live_lbl = tk.Label(body, text="", bg=COL_PANEL_BG, fg=COL_WHITE,
                                  font=("Segoe UI", self.fs(19), "bold"))
            live_lbl.grid(row=r, column=2, pady=1)

            high_lbl = tk.Label(body, text="", bg=COL_PANEL_BG, fg=COL_WHITE,
                                  font=("Segoe UI", self.fs(12), "bold"), anchor="e",
                                  cursor="hand2")
            high_lbl.grid(row=r, column=3, sticky="e", padx=self.fs(6))
            high_lbl.bind("<Double-Button-1>",
                          lambda e, _p=p: self.open_setpoint_editor(_p, "high"))

            self.value_labels[live_key] = live_lbl
            self.value_labels[high_key] = high_lbl
            self.value_labels[low_key] = low_lbl
            r += 1

            dot_px = self.fs(13)
            low_canvas = tk.Canvas(body, width=dot_px, height=dot_px, bg=COL_PANEL_BG,
                                     highlightthickness=0)
            low_oval = low_canvas.create_oval(1, 1, dot_px - 1, dot_px - 1,
                                                fill=COL_PANEL_BG, outline="")
            low_canvas.grid(row=r, column=1, sticky="w", padx=self.fs(7), pady=(1, self.fs(3)))

            high_canvas = tk.Canvas(body, width=dot_px, height=dot_px, bg=COL_PANEL_BG,
                                      highlightthickness=0)
            high_oval = high_canvas.create_oval(1, 1, dot_px - 1, dot_px - 1,
                                                  fill=COL_PANEL_BG, outline="")
            high_canvas.grid(row=r, column=3, sticky="e", padx=self.fs(7), pady=(1, self.fs(3)))

            self.alarm_canvases[p] = {
                "low": (low_canvas, low_oval),
                "high": (high_canvas, high_oval),
            }
            r += 1

            if idx < len(params) - 1:
                sep = tk.Frame(body, bg=COL_BLUE_LINE, height=1)
                sep.grid(row=r, column=0, columnspan=4, sticky="ew", pady=2, padx=2)
                r += 1

        bottom = tk.Frame(card, bg=COL_TITLE_NORM)
        bottom.pack(fill="x", side="bottom")
        self.ahu_label = tk.Label(bottom, text=self.config["labels"]["ahu_tag"],
                                    bg=COL_TITLE_NORM, fg=COL_MUTED,
                                    font=("Segoe UI", self.fs(8), "bold"))
        self.ahu_label.pack(side="left", padx=self.fs(7), pady=3)
        self.location_label = tk.Label(bottom, text=self.config["labels"]["location_tag"],
                                         bg=COL_TITLE_NORM, fg=COL_MUTED,
                                         font=("Segoe UI", self.fs(8), "bold"))
        self.location_label.pack(side="left", expand=True)
        self.device_label = tk.Label(bottom, text=self.config["labels"]["device_id"],
                                       bg=COL_TITLE_NORM, fg=COL_MUTED,
                                       font=("Segoe UI", self.fs(8), "bold"))
        self.device_label.pack(side="right", padx=self.fs(7), pady=3)

    def refresh_labels(self):
        self.title_label.config(text=self.config["labels"]["title"])
        self.slave_id_label.config(text=f"Slave ID: {self.config['connection']['slave_id']}")
        self.ahu_label.config(text=self.config["labels"]["ahu_tag"])
        self.location_label.config(text=self.config["labels"]["location_tag"])
        self.device_label.config(text=self.config["labels"]["device_id"])
        for p, lbl in self.param_header_labels.items():
            name = self.config["labels"][f"{p}_name"]
            unit = self.config["labels"][f"{p}_unit"]
            lbl.config(text=f"{name} {unit}")

    # ------------------------------------------------------------------
    # Dialog openers
    # ------------------------------------------------------------------
    def open_comm_settings(self):
        CommSettingsDialog(self.root, self.config["connection"], self.apply_comm_settings)

    def apply_comm_settings(self, new_conf):
        self.config["connection"] = new_conf
        self.refresh_labels()
        self.refresh_topbar()
        self.save_config()
        # Drop the old connection (if any) and immediately try again with
        # the NEW settings - this is what makes both the per-display
        # "Communication Configuration..." dialog AND the main window's
        # "Global Communication Settings" (apply to all 12) actually
        # (re)connect, instead of leaving the display sitting idle until
        # someone manually clicks Connect.
        self._manual_disconnect = False
        with self._config_lock:
            self._read_epoch += 1
        self.blank_all_values()
        self.set_diag("Applying new settings - reconnecting...")
        self._cmd_queue.put(("disconnect", None))
        self._last_reconnect_attempt = 0
        self._cmd_queue.put(("connect", True))

    def open_setpoint_editor(self, param, which):
        """Opens a small dialog to edit a HIGH or LOW setpoint (double-
        click on the value in the Live Display grid). Confirms before
        writing, actually writes the new value to the device over
        Modbus, and logs the change (or any failure) to the Audit
        Trail."""
        live_key, high_key, low_key = PARAM_KEYS[param]
        key = high_key if which == "high" else low_key
        name = self.config["labels"].get(f"{param}_name", param.upper())
        unit = self.config["labels"].get(f"{param}_unit", "")
        addr_meta = self.config["addresses"].get(key, {})
        decimals = addr_meta.get("decimals", 1)
        current = self.last_values.get(key)

        win = tk.Toplevel(self.root)
        win.title(f"Edit {which.upper()} Setpoint")
        win.configure(bg=COL_PANEL_BG)
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()
        win.geometry("380x230")
        try:
            win.update_idletasks()
            sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
            win.geometry(f"+{(sw - 380) // 2}+{(sh - 230) // 2}")
        except Exception:
            pass

        tk.Label(win, text=f"{name} - {which.upper()} Setpoint", bg=COL_PANEL_BG, fg=COL_WHITE,
                 font=("Segoe UI", 13, "bold")).pack(pady=(18, 4))
        tk.Label(win, text=f"Current value: "
                            f"{'--' if current is None else f'{current:.{decimals}f}'} {unit}"
                            f"      (address {addr_meta.get('address', '?')})",
                 bg=COL_PANEL_BG, fg=COL_MUTED, font=("Segoe UI", 9)).pack(pady=(0, 14))

        entry_row = tk.Frame(win, bg=COL_PANEL_BG)
        entry_row.pack()
        tk.Label(entry_row, text="New value:", bg=COL_PANEL_BG, fg=COL_WHITE,
                 font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 8))
        val_var = tk.StringVar(value="" if current is None else f"{current:.{decimals}f}")
        entry = tk.Entry(entry_row, textvariable=val_var, width=12, font=("Segoe UI", 11),
                          bg=COL_MENUBAR_BG, fg=COL_WHITE, insertbackground=COL_WHITE,
                          relief="flat", justify="center")
        entry.pack(side="left")
        tk.Label(entry_row, text=unit, bg=COL_PANEL_BG, fg=COL_MUTED,
                 font=("Segoe UI", 10)).pack(side="left", padx=(6, 0))
        entry.focus_set()
        entry.select_range(0, "end")

        status_lbl = tk.Label(win, text="", bg=COL_PANEL_BG, fg=COL_RED, font=("Segoe UI", 9))
        status_lbl.pack(pady=(8, 0))

        def do_save():
            try:
                new_val = float(val_var.get())
            except ValueError:
                status_lbl.config(text="Enter a valid number.")
                return
            if not messagebox.askyesno(
                    "Confirm Setpoint Write",
                    f"Write {which.upper()} setpoint for {name} to {new_val:.{decimals}f} {unit}?\n\n"
                    "This writes directly to the connected device over Modbus."):
                return
            self.request_setpoint_write(key, new_val)
            win.destroy()

        btn_row = tk.Frame(win, bg=COL_PANEL_BG)
        btn_row.pack(pady=18)
        tk.Button(btn_row, text="Write Setpoint", command=do_save, bg=COL_ACCENT_BLUE,
                  fg="#ffffff", activebackground=COL_ACCENT_BLUE_HOVER, activeforeground="#ffffff",
                  font=("Segoe UI", 10, "bold"), relief="flat", padx=16, pady=6,
                  cursor="hand2", bd=0).pack(side="left", padx=6)
        tk.Button(btn_row, text="Cancel", command=win.destroy, bg=COL_MENUBAR_BG, fg=COL_WHITE,
                  activebackground="#3d434c", activeforeground=COL_WHITE,
                  font=("Segoe UI", 10, "bold"), relief="flat", padx=16, pady=6,
                  cursor="hand2", bd=0).pack(side="left", padx=6)
        entry.bind("<Return>", lambda e: do_save())

    def open_address_mapping(self):
        AddressMappingDialog(self.root, self.config["addresses"],
                              self.config["connection"]["register_type"],
                              self.apply_addresses)

    def apply_addresses(self, new_addresses):
        self.config["addresses"] = new_addresses
        self.save_config()

    def open_labels_dialog(self):
        LabelsDialog(self.root, self.config["labels"], self.apply_labels)

    def apply_labels(self, new_labels):
        self.config["labels"] = new_labels
        self.refresh_labels()
        self.save_config()

    def reload_config(self):
        self.config = make_default_config(self.default_title_text, self.slave_id_default)
        self.refresh_labels()
        self.refresh_topbar()
        self.blank_all_values()

    def show_about(self):
        if PYMODBUS_AVAILABLE:
            try:
                import pymodbus
                pm = f"available (version {pymodbus.__version__})"
            except Exception:
                pm = "available (version unknown)"
        else:
            pm = "NOT installed (run: pip install pymodbus)"
        messagebox.showinfo(
            "About",
            "HMI Panel\n\n"
            "Modbus TCP live data panel with Modicon (40001-style) addressing,\n"
            "per-parameter High/Low alarms, and blinking connection status.\n\n"
            f"Config file: {self.config_file}\n"
            f"pymodbus: {pm}")

    # ------------------------------------------------------------------
    # Connection handling - ALL real network I/O (connect / read / test
    # read) happens on a background worker thread (see _worker_loop
    # below) - NEVER on the main Tkinter thread. This is what lets the
    # UI open instantly and stay responsive even if a device is slow,
    # unreachable, or times out.
    # ------------------------------------------------------------------
    def connect_device(self, silent=False):
        if not PYMODBUS_AVAILABLE:
            if not silent:
                messagebox.showerror("pymodbus not installed",
                                      "Install it with:  pip install pymodbus")
            self.set_diag("pymodbus is not installed - pip install pymodbus", True)
            return
        self._manual_disconnect = False
        with self._config_lock:
            self._read_epoch += 1
        self.set_diag("Connecting...")
        self._cmd_queue.put(("connect", silent))
        if self.audit_trail is not None:
            c = self.config["connection"]
            self.audit_trail.log("CONNECTION", self.config["labels"].get("title", self.default_title_text),
                                  "Connect requested", f"{c['ip']}:{c['port']}  Slave Id {c['slave_id']}")

    def disconnect_device(self):
        self._manual_disconnect = True
        with self._config_lock:
            self._read_epoch += 1
        self._cmd_queue.put(("disconnect", None))
        # Immediate, optimistic UI feedback - the worker thread confirms
        # (and actually closes the socket) a moment later. Bumping the
        # epoch above means even a read that was already in flight over
        # the network when this was clicked cannot repaint stale values
        # back onto the panel once it lands - drain_queue() will discard
        # it as belonging to the previous (now stale) epoch.
        self.connected = False
        self._prev_connected = False
        self.blank_all_values()
        self.set_diag("Disconnected by user", True)
        self.refresh_topbar()
        self.status_text.config(fg=COL_RED)
        # Any alarm that was still active on this display when it was
        # disconnected must leave the Active Alarms screen right away
        # and land in the Event Log marked DISCONNECTED - not linger
        # here showing a display that is no longer even connected.
        if self.alarm_manager is not None:
            self.alarm_manager.disconnect_alarms_for_display(self.config_suffix)
        if self.audit_trail is not None:
            self.audit_trail.log("CONNECTION", self.config["labels"].get("title", self.default_title_text),
                                  "Manual disconnect", "")

    def to_actual_address(self, addr):
        reg_type = self.config["connection"]["register_type"]
        base = MODICON_BASES.get(reg_type, 40001)
        actual = addr - base
        if actual < 0:
            raise ValueError(f"address {addr} is below base {base} for {reg_type}")
        return actual

    def test_read(self):
        if not PYMODBUS_AVAILABLE:
            messagebox.showerror("pymodbus not installed", "pip install pymodbus")
            return
        self.set_diag("Running test read...")
        self._cmd_queue.put(("test_read", None))

    # ------------------------------------------------------------------
    # BACKGROUND WORKER THREAD - the ONLY code in this class allowed to
    # touch the network / pymodbus. It talks to the UI thread only
    # through _value_queue (results going out) and _cmd_queue (commands
    # coming in from menu clicks). It never touches a Tkinter widget.
    # ------------------------------------------------------------------
    def _worker_loop(self):
        while not self._stop_event.is_set():
            try:
                while True:
                    try:
                        cmd, arg = self._cmd_queue.get_nowait()
                    except queue.Empty:
                        break
                    try:
                        if cmd == "connect":
                            self._worker_connect(silent=arg)
                        elif cmd == "disconnect":
                            self._worker_disconnect()
                        elif cmd == "test_read":
                            self._worker_test_read()
                        elif cmd == "write":
                            key, new_value = arg
                            self._worker_write_setpoint(key, new_value)
                    except Exception:
                        # A single bad command must never kill this
                        # display's worker thread - log it and keep going.
                        traceback.print_exc()

                with self._config_lock:
                    connected = self.connected
                    manual_disconnect = self._manual_disconnect
                    client = self.client

                if connected and client is not None:
                    self._worker_read_all()
                elif not manual_disconnect and PYMODBUS_AVAILABLE:
                    if time.time() - self._last_reconnect_attempt >= 5:
                        self._worker_connect(silent=True)
            except Exception:
                # Absolute last line of defence: whatever happens in a
                # loop iteration, this thread must still be alive next
                # second to keep trying - it must never die silently.
                traceback.print_exc()

            self._stop_event.wait(1.0)

    def _worker_connect(self, silent=False):
        with self._config_lock:
            c = dict(self.config["connection"])
            epoch = self._read_epoch
        self._last_reconnect_attempt = time.time()
        try:
            client = ModbusTcpClient(c["ip"], port=int(c["port"]), timeout=2)
            ok = client.connect()
            if ok:
                with self._config_lock:
                    self.client = client
                    self.connected = True
                self._value_queue.put(
                    ("status", True, f"Connected to {c['ip']}:{c['port']}", False, epoch))
            else:
                try:
                    client.close()
                except Exception:
                    pass
                with self._config_lock:
                    self.connected = False
                self._value_queue.put(
                    ("status", False,
                     f"Could not open TCP socket to {c['ip']}:{c['port']} (timeout)", True, epoch))
                if not silent:
                    self._value_queue.put((
                        "popup_error", "Connection Failed",
                        f"Could not connect to {c['ip']}:{c['port']}\n\n"
                        "Check: IP/port correct, device powered on, "
                        "same network/VLAN, no firewall blocking port 502."))
        except Exception as e:
            with self._config_lock:
                self.connected = False
            self._value_queue.put(("status", False, f"Connect error: {e}", True, epoch))
            if not silent:
                self._value_queue.put(("popup_error", "Connection Error", str(e)))

    def _worker_disconnect(self):
        with self._config_lock:
            client = self.client
            self.client = None
            self.connected = False
            epoch = self._read_epoch
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        self._value_queue.put(("status", False, "Disconnected by user", True, epoch))

    def _worker_read_all(self):
        with self._config_lock:
            c = dict(self.config["connection"])
            addresses = {k: dict(v) for k, v in self.config["addresses"].items()}
            client = self.client
            # Captured NOW, at the moment this read starts - if the user
            # hits Disconnect while this read is still in flight over the
            # network, self._read_epoch will have moved on by the time
            # this finishes, and drain_queue() will discard this whole
            # result as stale instead of repainting old values onto a
            # panel the user just disconnected.
            epoch = self._read_epoch

        if client is None:
            return

        results = {}
        ok_count = 0
        last_err = None
        for key, meta in addresses.items():
            addr = meta["address"]
            decimals = meta["decimals"]
            try:
                base = MODICON_BASES.get(c["register_type"], 40001)
                actual_addr = addr - base
                if actual_addr < 0:
                    raise ValueError(f"address {addr} is below base {base}")
                _, raw_value = self.raw_read(client, c, actual_addr)
                results[key] = (raw_value, decimals)
                ok_count += 1
            except Exception as e:
                last_err = f"{key} (addr {addr}): {e}"
                results[key] = (None, decimals)   # blank this one - no response

        total = len(addresses)
        if ok_count == 0:
            with self._config_lock:
                self.connected = False
                self._manual_disconnect = False
            diag, is_error = f"All reads failed - {last_err}", True
        elif last_err:
            diag, is_error = f"{ok_count}/{total} OK - last error: {last_err}", True
        else:
            diag, is_error = f"Last update OK - {time.strftime('%H:%M:%S')}", False

        self._value_queue.put(("values", results, diag, is_error, epoch))

    def _worker_test_read(self):
        with self._config_lock:
            c = dict(self.config["connection"])
            meta = dict(self.config["addresses"]["temp_live"])
        try:
            base = MODICON_BASES.get(c["register_type"], 40001)
            actual_addr = meta["address"] - base
            if actual_addr < 0:
                raise ValueError(f"address {meta['address']} is below base {base}")
            client = ModbusTcpClient(c["ip"], port=int(c["port"]), timeout=3)
            if not client.connect():
                self._value_queue.put(("popup_error", "Test Read",
                                        f"Could not open socket to {c['ip']}:{c['port']}"))
                return
            raw_regs, raw_value = self.raw_read(client, c, actual_addr)
            client.close()
            scaled = raw_value / (10 ** meta["decimals"]) if (
                meta["decimals"] > 0 and c["data_type"] != "32-bit Float") else raw_value
            self._value_queue.put((
                "popup_info", "Test Read - TEMP Live",
                f"Modicon address entered: {meta['address']}\n"
                f"Actual protocol address used: {actual_addr}\n"
                f"Register(s) read: {raw_regs}\n"
                f"Decoded raw value: {raw_value}\n"
                f"Scaled value (with {meta['decimals']} decimals): {scaled}"))
        except Exception as e:
            self._value_queue.put(("popup_error", "Test Read Failed", str(e)))

    def _worker_write_setpoint(self, key, new_scaled_value):
        """Writes a new HIGH/LOW setpoint value to the device. Runs on
        the background worker thread - never touches Tk widgets
        directly, only ever talks back to the UI thread via
        self._value_queue (popup_info / popup_error), same as every
        other worker method."""
        with self._config_lock:
            c = dict(self.config["connection"])
            addr_meta = dict(self.config["addresses"].get(key, {}))
            client = self.client
            connected = self.connected
        display_name = self.config["labels"].get("title", self.default_title_text)

        if not connected or client is None:
            self._value_queue.put(("popup_error", "Write Failed",
                                    "Cannot write the setpoint - this display is not "
                                    "connected right now."))
            if self.audit_trail is not None:
                self.audit_trail.log("SETPOINT", display_name, "Write FAILED (not connected)",
                                      f"{key} -> {new_scaled_value}")
            return
        if not addr_meta:
            self._value_queue.put(("popup_error", "Write Failed",
                                    f"No address is configured for '{key}'."))
            return

        try:
            addr = addr_meta["address"]
            decimals = addr_meta.get("decimals", 1)
            data_type = c["data_type"]
            base = MODICON_BASES.get(c["register_type"], 40001)
            actual_addr = addr - base
            if actual_addr < 0:
                raise ValueError(f"address {addr} is below base {base}")

            encode_value = new_scaled_value if data_type == "32-bit Float" else \
                round(new_scaled_value * (10 ** decimals))
            regs = encode_registers(encode_value, data_type, c["byte_order"])

            slave = c["slave_id"]
            ok, last_exc = False, None
            for kwargs in ({"slave": slave}, {"unit": slave}, {}):
                try:
                    if len(regs) == 1:
                        rr = client.write_register(actual_addr, regs[0], **kwargs)
                    else:
                        rr = client.write_registers(actual_addr, regs, **kwargs)
                    if rr is not None and not rr.isError():
                        ok = True
                        break
                    last_exc = Exception("Device returned a Modbus exception for this write "
                                          "(check the register is writable)")
                except TypeError as e:
                    last_exc = e
                    continue
                except Exception as e:
                    last_exc = e
                    break
            if not ok:
                raise last_exc or Exception("Write failed")

            self._value_queue.put(("popup_info", "Setpoint Written",
                                    f"{display_name}: {key} setpoint written successfully - "
                                    f"new value {new_scaled_value:.{decimals}f}"))
            if self.audit_trail is not None:
                self.audit_trail.log("SETPOINT", display_name, "Setpoint written",
                                      f"{key}  ->  {new_scaled_value:.{decimals}f}   "
                                      f"(address {addr}, register {actual_addr})")
        except Exception as e:
            traceback.print_exc()
            self._value_queue.put(("popup_error", "Write Failed",
                                    f"Could not write the setpoint:\n{e}"))
            if self.audit_trail is not None:
                self.audit_trail.log("SETPOINT", display_name, "Write FAILED",
                                      f"{key} -> {new_scaled_value}   error: {e}")

    def request_setpoint_write(self, key, new_scaled_value):
        """Public entry point (called from the UI thread) to queue a
        setpoint write - the actual Modbus write happens on the
        background worker thread, same as every other device operation
        in this app, so it never blocks the UI."""
        self._cmd_queue.put(("write", (key, new_scaled_value)))

    # ------------------------------------------------------------------
    # UI-THREAD queue drainer - runs every ~400ms, ONLY on the main
    # thread. This is the single place worker-thread results become
    # actual widget updates, so every Tkinter call in this class stays
    # on the main thread as required.
    # ------------------------------------------------------------------
    def drain_queue(self):
        try:
            while True:
                msg = self._value_queue.get_nowait()
                kind = msg[0]
                if kind == "status":
                    _, connected, diag, is_error, epoch = msg
                    if epoch != self._read_epoch:
                        continue   # stale - a newer connect/disconnect has happened since
                    self.connected = connected
                    self.set_diag(diag, is_error)
                elif kind == "values":
                    _, results, diag, is_error, epoch = msg
                    if epoch != self._read_epoch:
                        continue   # stale - this read started before the last Disconnect
                    for key, (raw_value, decimals) in results.items():
                        self.set_display_value(key, raw_value, decimals)
                    self.set_diag(diag, is_error)
                elif kind == "popup_error":
                    _, title, text = msg
                    messagebox.showerror(title, text)
                elif kind == "popup_info":
                    _, title, text = msg
                    messagebox.showinfo(title, text)
        except queue.Empty:
            pass
        except Exception:
            traceback.print_exc()

        try:
            self.update_alarms_and_colors()
            self.refresh_topbar()
            # Catches EVERY way this display can go from connected to
            # not-connected (manual Disconnect already handles itself
            # instantly - this is the backstop for a lost connection /
            # failed reads that the worker thread detected on its own).
            if self._prev_connected and not self.connected and self.alarm_manager is not None:
                self.alarm_manager.disconnect_alarms_for_display(self.config_suffix)
            self._prev_connected = self.connected
        except Exception:
            traceback.print_exc()

        self.root.after(400, self.drain_queue)

    def raw_read(self, client, c, address):
        slave = c["slave_id"]
        reg_type = c["register_type"]
        data_type = c["data_type"]
        count = 1 if reg_type == "Coil" else registers_needed(data_type)

        if reg_type == "Holding Register":
            func = client.read_holding_registers
        elif reg_type == "Input Register":
            func = client.read_input_registers
        else:
            func = client.read_coils

        rr = None
        last_exc = None
        for kwargs in ({"slave": slave}, {"unit": slave}, {}):
            try:
                rr = func(address, count, **kwargs)
                last_exc = None
                break
            except TypeError as e:
                last_exc = e
                continue
        if rr is None:
            raise Exception(f"Could not call read function ({last_exc})")

        if rr.isError():
            raise Exception(f"Device returned Modbus exception at address {address} "
                             f"(check slave id / address / register type)")

        if reg_type == "Coil":
            val = 1.0 if rr.bits[0] else 0.0
            return rr.bits, val

        raw_regs = rr.registers
        raw_value = decode_registers(raw_regs, data_type, c["byte_order"])
        return raw_regs, raw_value

    def set_display_value(self, key, raw_value, decimals):
        lbl = self.value_labels.get(key)
        if lbl is None:
            return

        if raw_value is None:
            lbl.config(text="")              # BLANK - no response from field
            self.last_values[key] = None
            return

        scaled = raw_value
        data_type = self.config["connection"]["data_type"]
        if data_type != "32-bit Float" and decimals > 0:
            scaled = raw_value / (10 ** decimals)

        self.last_values[key] = scaled
        if key.endswith("_live"):
            lbl.config(text=f"{scaled:.{decimals}f}")
        else:
            lbl.config(text=f"{scaled:+.{decimals}f}")

    def blank_all_values(self):
        for key, lbl in self.value_labels.items():
            lbl.config(text="", fg=COL_WHITE)
            self.last_values[key] = None
        self.alarms = {p: {"high": False, "low": False} for p in PARAM_KEYS}

    # ------------------------------------------------------------------
    # Alarms: compare LIVE vs HIGH/LOW setpoints per parameter, colour
    # the live value text steady, and arm the blinking dot + setpoint text.
    # ------------------------------------------------------------------
    def update_alarms_and_colors(self):
        for p, (live_key, high_key, low_key) in PARAM_KEYS.items():
            live = self.last_values.get(live_key)
            high = self.last_values.get(high_key)
            low = self.last_values.get(low_key)

            live_lbl = self.value_labels.get(live_key)

            if live is None:
                # No data this cycle (device disconnected / unreachable).
                # Freeze whatever alarm state we last had - do NOT clear
                # any active alarm just because the reading went blank,
                # so a display that drops offline mid-alarm keeps that
                # alarm showing (with its last known PV) instead of
                # silently disappearing from the Alarm screen.
                continue

            alarm_high = (high is not None and live > high)
            alarm_low = (low is not None and live < low)
            prev = self.alarms.get(p, {"high": False, "low": False})
            self.alarms[p] = {"high": alarm_high, "low": alarm_low}

            if live_lbl is not None:
                if alarm_high:
                    live_lbl.config(fg=COL_RED)
                elif alarm_low:
                    live_lbl.config(fg=COL_YELLOW)
                else:
                    live_lbl.config(fg=COL_WHITE)

            # ---- Report to the central Alarm Manager --------------------
            if self.alarm_manager is not None:
                name = self.config["labels"].get(f"{p}_name", p.upper())
                unit = self.config["labels"].get(f"{p}_unit", "")
                display_name = self.config["labels"].get("title", self.default_title_text)
                dec = self.config["addresses"].get(live_key, {}).get("decimals", 1)
                pv_text = f"{live:.{dec}f}"

                high_id = f"{self.config_suffix}:{p}:HIGH"
                if alarm_high:
                    # Called every cycle while true - creates the
                    # occurrence the first time, just refreshes the
                    # last-known PV on every call after that.
                    self.alarm_manager.raise_alarm(
                        high_id, display_name, f"{name} {unit}".strip(), "HIGH",
                        pv_text, f"{high:.{dec}f}" if high is not None else "")
                elif prev["high"]:
                    self.alarm_manager.clear_alarm(high_id)

                low_id = f"{self.config_suffix}:{p}:LOW"
                if alarm_low:
                    self.alarm_manager.raise_alarm(
                        low_id, display_name, f"{name} {unit}".strip(), "LOW",
                        pv_text, f"{low:.{dec}f}" if low is not None else "")
                elif prev["low"]:
                    self.alarm_manager.clear_alarm(low_id)

    # ------------------------------------------------------------------
    # Called once, from the shared File > Exit handler in main(), for
    # EVERY panel - saves that panel's config and drops its connection.
    # ------------------------------------------------------------------
    def cleanup_on_exit(self):
        try:
            self.save_config()
        except Exception:
            traceback.print_exc()
        self._stop_event.set()
        with self._config_lock:
            client = self.client
            self.client = None
            self.connected = False
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


def main():
    # Quiet down pymodbus's own connection/timeout logging so the
    # terminal isn't flooded with retry noise for unreachable devices -
    # the same information is already shown in each panel's on-screen
    # diagnostics line.
    try:
        import logging
        logging.getLogger("pymodbus").setLevel(logging.CRITICAL)
    except Exception:
        pass

    root = tk.Tk()

    # No matter what goes wrong inside any button/menu click, timer, or
    # dialog callback anywhere in this app, log it to the terminal and
    # KEEP RUNNING - never let a single bad callback close the software.
    def _tk_exception_handler(exc, val, tb):
        print("=" * 70)
        print("Caught an error in a UI callback (software keeps running):")
        print("=" * 70)
        traceback.print_exception(exc, val, tb)
    root.report_callback_exception = _tk_exception_handler

    style = ttk.Style()
    try:
        style.theme_use("clam")
    except Exception:
        pass
    # Dark-themed dropdowns so the configuration dialogs match the
    # rest of the dark, high-contrast UI instead of standing out as
    # stock light-grey Windows widgets.
    try:
        style.configure("TCombobox", fieldbackground=COL_MENUBAR_BG,
                         background=COL_MENUBAR_BG, foreground=COL_WHITE,
                         arrowcolor=COL_WHITE, bordercolor=COL_PANEL_BORDER,
                         lightcolor=COL_MENUBAR_BG, darkcolor=COL_MENUBAR_BG)
        style.map("TCombobox",
                  fieldbackground=[("readonly", COL_MENUBAR_BG)],
                  foreground=[("readonly", COL_WHITE)],
                  selectbackground=[("readonly", COL_MENUBAR_BG)],
                  selectforeground=[("readonly", COL_WHITE)])
        # Dark Treeview styling for the full-screen Alarm / Event Log window.
        style.configure("Alarm.Treeview", background=COL_PANEL_BG,
                         fieldbackground=COL_PANEL_BG, foreground=COL_WHITE,
                         rowheight=28, borderwidth=0, font=("Segoe UI", 10))
        style.configure("Alarm.Treeview.Heading", background=COL_TOPBAR_BG,
                         foreground=COL_WHITE, font=("Segoe UI", 10, "bold"),
                         relief="flat")
        style.map("Alarm.Treeview.Heading", background=[("active", COL_MENU_HOVER)])
        style.map("Alarm.Treeview", background=[("selected", COL_ACCENT_BLUE)],
                  foreground=[("selected", "#ffffff")])
        # Dark scrollbars for the Active Alarms / Event Log trees.
        style.configure("Alarm.Vertical.TScrollbar", background=COL_MENUBAR_BG,
                         troughcolor=COL_PANEL_BG, bordercolor=COL_PANEL_BORDER,
                         arrowcolor=COL_WHITE, relief="flat")
        style.map("Alarm.Vertical.TScrollbar", background=[("active", COL_ACCENT_BLUE)])
        style.configure("Alarm.Horizontal.TScrollbar", background=COL_MENUBAR_BG,
                         troughcolor=COL_PANEL_BG, bordercolor=COL_PANEL_BORDER,
                         arrowcolor=COL_WHITE, relief="flat")
        style.map("Alarm.Horizontal.TScrollbar", background=[("active", COL_ACCENT_BLUE)])
    except Exception:
        pass

    # ------------------------------------------------------------------
    # ONE full-screen window sized to the ACTUAL screen resolution, with
    # no OS title bar and therefore no minimize/maximize/close buttons.
    # Use File > Exit in the menu below to quit - there is no other way
    # to close this window, so it can never close itself unexpectedly.
    # ------------------------------------------------------------------
    screen_w = root.winfo_screenwidth()
    screen_h = root.winfo_screenheight()
    root.geometry(f"{screen_w}x{screen_h}+0+0")
    root.overrideredirect(True)
    root.configure(bg=COL_BG_OUTER)

    # Belt-and-braces: force this borderless window to the front and
    # give it focus, so it can never end up open-but-hidden behind
    # another window on startup.
    root.lift()
    root.attributes("-topmost", True)
    root.after(300, lambda: root.attributes("-topmost", False))
    root.focus_force()

    # ------------------------------------------------------------------
    # LOADING / CLOSING OVERLAY - one reusable full-screen frame used at
    # three moments: (1) initial startup, while the menu/live/alarm/
    # report/trends/audit screens are still being constructed, (2) when
    # LIVE DISPLAY is opened before all 12 panels are done building, and
    # (3) while Exit is cleaning up (saving configs, closing Modbus
    # sockets, closing the database) before the window actually closes.
    # It sits on top of everything else and is shown/hidden on demand.
    # ------------------------------------------------------------------
    loading_overlay = tk.Frame(root, bg="#0d0f12")
    loading_title_lbl = tk.Label(loading_overlay, text="", bg="#0d0f12", fg=COL_WHITE,
                                  font=("Segoe UI", 26, "bold"))
    loading_title_lbl.place(relx=0.5, rely=0.46, anchor="center")
    loading_sub_lbl = tk.Label(loading_overlay, text="", bg="#0d0f12", fg=COL_MUTED,
                                font=("Segoe UI", 13))
    loading_sub_lbl.place(relx=0.5, rely=0.53, anchor="center")
    loading_state = {"base_sub": "", "dot_i": 0, "anim_job": None}

    def _tick_loading_anim():
        loading_state["dot_i"] = (loading_state["dot_i"] + 1) % 4
        try:
            loading_sub_lbl.config(text=loading_state["base_sub"] + "." * loading_state["dot_i"])
        except Exception:
            return
        loading_state["anim_job"] = root.after(300, _tick_loading_anim)

    def show_loading(title, sub="Please wait"):
        loading_state["base_sub"] = sub
        loading_state["dot_i"] = 0
        loading_title_lbl.config(text=title)
        loading_sub_lbl.config(text=sub)
        loading_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
        loading_overlay.lift()
        if loading_state["anim_job"] is None:
            _tick_loading_anim()

    def hide_loading():
        job = loading_state["anim_job"]
        if job is not None:
            try:
                root.after_cancel(job)
            except Exception:
                pass
            loading_state["anim_job"] = None
        loading_overlay.place_forget()

    def pump_loading():
        # Forces Tk to actually process the animation's after() callback
        # and repaint the overlay RIGHT NOW, even though we are still in
        # the middle of long, synchronous, blocking setup code (building
        # the Report / Trends / Audit screens etc.) where the normal
        # mainloop() isn't running yet to do this on its own.
        try:
            root.update()
        except Exception:
            pass

    show_loading("HMI PANEL", "Loading, please wait")
    pump_loading()

    # Work out how big each of the 12 panels will actually be on THIS
    # screen, then derive a font-scale factor from that so TEMP/RH/DP
    # are always fully visible and readable, never clipped.
    panel_w = screen_w // GRID_COLS
    panel_h = (screen_h - LIVE_TOP_TOTAL_HEIGHT) // GRID_ROWS
    font_scale = min(panel_w / REF_PANEL_W, panel_h / REF_PANEL_H)
    font_scale = max(MIN_FONT_SCALE, min(MAX_FONT_SCALE, font_scale))

    apps = []           # filled in progressively, one HMIApp per panel
    apps_by_index = {}  # display index -> HMIApp, filled in as each builds

    # Local SQLite database (hmi_panel_data.db, next to the config
    # files) that gives the Event Log, Audit Trail and Trend history
    # real persistence across restarts. All writes happen on a
    # background thread so this never slows down the UI. If the
    # database can't be opened for any reason, the software falls back
    # to RAM-only history for this session rather than failing to start.
    db = PanelDatabase(DB_PATH)
    if not db.ok:
        print(f"Warning: local database unavailable ({db.error}); "
              f"history will not be saved between sessions this run.")

    alarm_manager = AlarmManager(root, db=db)
    audit_trail = AuditTrail(db=db)

    def load_history_from_db():
        # These issue SELECT queries against the local SQLite file -
        # normally fast, but on a long-running installation with a big
        # history the read is no longer instant. Doing it here (right
        # after the start menu is already drawn) instead of before the
        # window is even built is what keeps the window itself popping
        # up immediately every time, regardless of database size.
        try:
            alarm_manager.load_from_db()
            audit_trail.load_from_db()
            audit_trail.log("SYSTEM", "ALL", "Software started",
                             f"{NUM_DISPLAYS}-display HMI Panel, screen {screen_w}x{screen_h}")
        except Exception:
            traceback.print_exc()

    # ------------------------------------------------------------------
    # SCREEN STACK - three full-screen frames sharing the same grid
    # cell so switching between them is an instant tkraise(), never a
    # rebuild. This is also what makes startup fast: only the light
    # centre START MENU is built and shown first; the heavy 12-panel
    # Live Display is constructed in the background right after, a
    # single panel per idle tick, while the operator is still looking
    # at the menu - so the window itself appears on screen almost
    # instantly instead of freezing while 12 panels get built.
    # ------------------------------------------------------------------
    container = tk.Frame(root, bg=COL_BG_OUTER)
    container.pack(side="top", fill="both", expand=True)
    container.grid_rowconfigure(0, weight=1)
    container.grid_columnconfigure(0, weight=1)

    menu_screen = tk.Frame(container, bg=COL_MENU_SCREEN_BG)
    live_screen = tk.Frame(container, bg=COL_BG_OUTER)
    alarm_screen = tk.Frame(container, bg=COL_BG_OUTER)
    report_screen = tk.Frame(container, bg=COL_BG_OUTER)
    trends_screen = tk.Frame(container, bg=COL_BG_OUTER)
    audit_screen = tk.Frame(container, bg=COL_BG_OUTER)
    for f in (menu_screen, live_screen, alarm_screen, report_screen, trends_screen, audit_screen):
        f.grid(row=0, column=0, sticky="nsew")

    screen_state = {"current": "menu", "previous": "menu"}

    def show_screen(name):
        if screen_state["current"] != name:
            screen_state["previous"] = screen_state["current"]
        screen_state["current"] = name
        {"menu": menu_screen, "live": live_screen, "alarm": alarm_screen,
         "report": report_screen, "trends": trends_screen,
         "audit": audit_screen}[name].tkraise()
        if name == "alarm":
            refresh_alarm_screen(True, force=True)
        elif name == "report":
            refresh_report_screen()
        elif name == "trends":
            refresh_trends_screen()
        elif name == "audit":
            refresh_audit_screen()

    def back_from_alarm():
        show_screen(screen_state["previous"] if screen_state["previous"] != "alarm" else "live")

    def back_from_report():
        show_screen(screen_state["previous"] if screen_state["previous"] != "report" else "live")

    def back_from_trends():
        show_screen(screen_state["previous"] if screen_state["previous"] != "trends" else "live")

    def back_from_audit():
        show_screen(screen_state["previous"] if screen_state["previous"] != "audit" else "live")

    # ---- Small helper: a Treeview with both a vertical and a
    # horizontal scrollbar attached - used by the Report screen and the
    # Alarm screen, both of which have tables wider than the window. ----
    def make_scrollable_tree(parent, columns, height, selectmode="browse"):
        holder = tk.Frame(parent, bg=COL_BG_OUTER)
        tree = ttk.Treeview(holder, columns=columns, show="headings",
                             style="Alarm.Treeview", height=height, selectmode=selectmode)
        vsb = ttk.Scrollbar(holder, orient="vertical", command=tree.yview,
                             style="Alarm.Vertical.TScrollbar")
        hsb = ttk.Scrollbar(holder, orient="horizontal", command=tree.xview,
                             style="Alarm.Horizontal.TScrollbar")
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        holder.grid_rowconfigure(0, weight=1)
        holder.grid_columnconfigure(0, weight=1)
        return holder, tree

    # ---- Shared "export finished" dialog - every PDF export in the
    # app (Report, Alarm Event Log, Trends) uses this same dialog, with
    # an "Open Report" button that opens the generated file in whatever
    # PDF viewer is installed on this machine. ----
    def open_exported_file(path):
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # noqa: only reached on Windows
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as e:
            traceback.print_exc()
            messagebox.showerror("Open Report", f"Could not open the file automatically:\n{e}\n\n"
                                                   f"It was still saved at:\n{path}")

    def show_export_done_dialog(kind, path):
        win = tk.Toplevel(root)
        win.title(f"{kind} Exported")
        win.configure(bg=COL_PANEL_BG)
        win.resizable(False, False)
        win.transient(root)
        win.grab_set()
        w, h = 480, 190
        win.geometry(f"{w}x{h}+{(screen_w - w) // 2}+{(screen_h - h) // 2}")

        tk.Label(win, text=f"{kind} exported successfully", bg=COL_PANEL_BG, fg=COL_WHITE,
                 font=("Segoe UI", 13, "bold")).pack(pady=(22, 6))
        tk.Label(win, text=path, bg=COL_PANEL_BG, fg=COL_MUTED, font=("Segoe UI", 9),
                 wraplength=430, justify="center").pack(pady=(0, 18))

        btn_row = tk.Frame(win, bg=COL_PANEL_BG)
        btn_row.pack()
        tk.Button(btn_row, text="\U0001f4c4 Open Report", bg=COL_ACCENT_BLUE, fg="#ffffff",
                  activebackground=COL_ACCENT_BLUE_HOVER, activeforeground="#ffffff",
                  font=("Segoe UI", 10, "bold"), relief="flat", padx=18, pady=7,
                  cursor="hand2", bd=0,
                  command=lambda: (open_exported_file(path), win.destroy())
                  ).pack(side="left", padx=6)
        tk.Button(btn_row, text="Close", command=win.destroy,
                  bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
                  activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
                  relief="flat", padx=18, pady=7, cursor="hand2", bd=0
                  ).pack(side="left", padx=6)

    # ==================================================================
    # 1) START MENU SCREEN - full screen, a tile grid centred on screen
    #    (not a top toolbar). This is what the operator sees the
    #    instant the software opens.
    # ==================================================================
    tk.Label(menu_screen, text="HMI PANEL",
             bg=COL_MENU_SCREEN_BG, fg=COL_WHITE,
             font=("Segoe UI", 42, "bold")).place(relx=0.5, rely=0.16, anchor="center")
    tk.Frame(menu_screen, bg=COL_ACCENT_BLUE, width=140, height=3
             ).place(relx=0.5, rely=0.215, anchor="center")
    tk.Label(menu_screen, text=f"{NUM_DISPLAYS}-DISPLAY MODBUS TCP MONITOR   "
                                f"({screen_w} x {screen_h})",
             bg=COL_MENU_SCREEN_BG, fg=COL_MUTED,
             font=("Segoe UI", 12)).place(relx=0.5, rely=0.255, anchor="center")

    menu_grid = tk.Frame(menu_screen, bg=COL_MENU_SCREEN_BG)
    menu_grid.place(relx=0.5, rely=0.56, anchor="center")

    TILE_W, TILE_H = 250, 118

    def build_tile(parent, row, col, icon, title, subtitle, accent, command):
        # A plain, standard button - static colored border for visual
        # grouping, no hover recolor/resize effect. Tk's own default
        # press feedback (brief activebackground flash on click) is the
        # only visual change, exactly like a normal button.
        btn = tk.Button(parent, text=f"{icon}\n{title}\n{subtitle}", command=command,
                         bg=COL_MENUBAR_BG, fg="#ffffff", activebackground=COL_MENUBAR_BG,
                         activeforeground="#ffffff", font=("Segoe UI", 12, "bold"),
                         relief="flat", bd=0, highlightbackground=accent,
                         highlightcolor=accent, highlightthickness=2,
                         width=TILE_W // 10, height=5, cursor="hand2", justify="center")
        btn.grid(row=row, column=col, padx=12, pady=12)
        return btn

    build_tile(menu_grid, 0, 0, "\u25b6", "LIVE DISPLAY", "View all 12 panels",
               COL_ACCENT_BLUE, lambda: open_live_display())
    menu_alarm_btn = build_tile(menu_grid, 0, 1, "\u26a0", "ALARMS", "0 active",
                                 COL_ALARM_BRIGHT_RED, lambda: show_screen("alarm"))
    build_tile(menu_grid, 0, 2, "\U0001f4c4", "REPORT", "Data log & export",
               "#2fa365", lambda: show_screen("report"))
    build_tile(menu_grid, 1, 0, "\U0001f4c8", "TRENDS", "Live charts per display",
               "#7a5cff", lambda: show_screen("trends"))
    build_tile(menu_grid, 1, 1, "\U0001f4cb", "AUDIT TRAIL", "Operator action log",
               "#4fc3f7", lambda: show_screen("audit"))
    build_tile(menu_grid, 1, 2, "\u2716", "EXIT", "Close the software",
               "#e05252", lambda: do_exit())

    # ---- Bottom status strip - live clock + a quick connected/alarm
    # summary, so the operator gets a sense of plant status even before
    # opening a screen (a standard SCADA home-screen touch). ----
    menu_status_strip = tk.Frame(menu_screen, bg=COL_MENU_SCREEN_BG)
    menu_status_strip.place(relx=0.5, rely=0.90, anchor="center")
    menu_clock_lbl = tk.Label(menu_status_strip, text="", bg=COL_MENU_SCREEN_BG,
                               fg=COL_WHITE, font=("Segoe UI", 12, "bold"))
    menu_clock_lbl.pack(side="left", padx=18)
    menu_stats_lbl = tk.Label(menu_status_strip, text="", bg=COL_MENU_SCREEN_BG,
                               fg=COL_MUTED, font=("Segoe UI", 10))
    menu_stats_lbl.pack(side="left", padx=18)

    def tick_menu_status():
        try:
            if screen_state["current"] == "menu":
                menu_clock_lbl.config(
                    text=datetime.datetime.now().strftime("%Y-%m-%d   %H:%M:%S"))
                connected_n = sum(1 for a in apps if a.connected)
                active_n = alarm_manager.active_count()
                menu_stats_lbl.config(
                    text=f"Displays connected: {connected_n} / {NUM_DISPLAYS}      "
                         f"Active alarms: {active_n}")
        except Exception:
            pass
        root.after(1000, tick_menu_status)

    pump_loading()

    # ==================================================================
    # 2) LIVE DISPLAY SCREEN - the original shared main menu bar plus
    #    the 12-panel grid, now living inside live_screen instead of
    #    directly in root.
    # ==================================================================
    # Hint strip - sits at the very top of the screen, ABOVE the button
    # bar (rather than trailing off to the right of the buttons). Height
    # is LOCKED (pack_propagate(False)) so it always matches
    # HINT_STRIP_HEIGHT exactly - otherwise the panels below would get
    # less room than font_scale assumed, and TEMP/RH/DP text would be
    # clipped.
    hint_strip = tk.Frame(live_screen, bg=COL_TOPBAR_BG, height=HINT_STRIP_HEIGHT)
    hint_strip.pack(side="top", fill="x")
    hint_strip.pack_propagate(False)
    tk.Label(hint_strip, text="Hover near the top of a display for its menu",
             bg=COL_TOPBAR_BG, fg=COL_MUTED, font=("Segoe UI", 9, "italic")
             ).pack(side="top", pady=(3, 1))

    main_menu = tk.Frame(live_screen, bg=COL_TOPBAR_BG, height=MAIN_MENU_HEIGHT,
                          highlightbackground=COL_PANEL_BORDER, highlightthickness=1)
    main_menu.pack(side="top", fill="x")
    main_menu.pack_propagate(False)

    # Slim bright accent line under the main bar - a small but very
    # "polished dashboard" touch that also cleanly separates the menu
    # bar from the display grid below it.
    tk.Frame(live_screen, bg=COL_ACCENT_BLUE, height=ACCENT_LINE_HEIGHT).pack(side="top", fill="x")

    def save_all():
        errors = []
        for a in apps:
            try:
                a.save_config()
            except Exception as e:
                errors.append(str(e))
                traceback.print_exc()
        if errors:
            messagebox.showerror("Save Error",
                                  f"{len(errors)} display(s) failed to save:\n" +
                                  "\n".join(errors[:5]))
        else:
            messagebox.showinfo("Saved", f"All {len(apps)} display configurations saved.")

    def reload_all():
        if messagebox.askyesno(
                "Reload Defaults",
                f"Reload the DEFAULT configuration for all {NUM_DISPLAYS} displays?\n"
                "Any unsaved changes will be lost."):
            for a in apps:
                try:
                    a.reload_config()
                except Exception:
                    traceback.print_exc()

    def open_global_comm_settings():
        try:
            GlobalCommSettingsDialog(root, apps, NUM_DISPLAYS)
        except Exception as e:
            traceback.print_exc()
            messagebox.showerror("Error", f"Could not open Global Communication "
                                           f"Settings:\n{e}")

    def do_exit(event=None):
        # Guard against the Escape key (or any stray event) firing this
        # more than once, or firing while a dialog already has it open.
        if getattr(do_exit, "_running", False):
            return
        do_exit._running = True
        try:
            if messagebox.askyesno("Exit", "Exit the HMI Panel application?\n"
                                            "All display configurations will be saved first."):
                # Cleanup below (saving 12 configs, closing 12 Modbus
                # sockets, flushing and closing the SQLite database) is
                # a handful of small, fast steps individually, but can
                # add up to a noticeable pause on a loaded system - show
                # a closing overlay for the whole duration instead of
                # letting the window appear to hang with no feedback.
                show_loading("CLOSING", "Saving data, please wait")
                pump_loading()
                audit_trail.log("SYSTEM", "ALL", "Software exit requested", "")
                for n, a in enumerate(apps):
                    try:
                        a.cleanup_on_exit()
                    except Exception:
                        traceback.print_exc()
                    if n % 3 == 0:
                        pump_loading()   # keep the closing animation moving
                try:
                    db.close()
                except Exception:
                    traceback.print_exc()
                pump_loading()
                root.destroy()
        finally:
            do_exit._running = False

    def connect_all_displays():
        audit_trail.log("CONNECTION", "ALL", "Connect All requested", f"{len(apps)} displays")
        errors = []
        for a in apps:
            try:
                a.connect_device(silent=True)
            except Exception as e:
                errors.append(f"Display: {e}")
                traceback.print_exc()
        msg = (f"Connect requested for all {len(apps)} displays.\n"
               "Each display connects in the background - watch its status "
               "dot at the top of that panel (green = connected).")
        if errors:
            msg += f"\n\n{len(errors)} display(s) hit an immediate error:\n" + "\n".join(errors[:5])
        messagebox.showinfo("Connect All", msg)

    def disconnect_all_displays():
        audit_trail.log("CONNECTION", "ALL", "Disconnect All requested", f"{len(apps)} displays")
        errors = []
        for a in apps:
            try:
                a.disconnect_device()
            except Exception as e:
                errors.append(f"Display: {e}")
                traceback.print_exc()
        messagebox.showinfo("Disconnect All", f"Disconnect requested for all {len(apps)} displays.")

    menubtn_style = dict(bg=COL_TOPBAR_BG, fg=COL_WHITE, font=("Segoe UI", 11, "bold"),
                          relief="flat", padx=12, pady=6, activebackground=COL_MENU_HOVER,
                          activeforeground=COL_WHITE, cursor="hand2")

    # ---- Menu (go back to the centre start menu) ----
    tk.Button(main_menu, text="\u2302 Menu", command=lambda: show_screen("menu"),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=(6, 4), pady=4)

    # ---- File menu ----
    file_btn = tk.Menubutton(main_menu, text="File", **menubtn_style)
    file_btn.pack(side="left")
    file_menu = tk.Menu(file_btn, tearoff=0)
    file_btn.config(menu=file_menu)

    file_menu.add_command(label="Save All Configurations", command=save_all)

    save_sub = tk.Menu(file_menu, tearoff=0)
    load_sub = tk.Menu(file_menu, tearoff=0)

    file_menu.add_cascade(label="Save Configuration As... (pick a display)", menu=save_sub)
    file_menu.add_cascade(label="Load Configuration... (pick a display)", menu=load_sub)
    file_menu.add_separator()
    file_menu.add_command(label=f"Reload Default Configuration (all {NUM_DISPLAYS} displays)",
                           command=reload_all)
    file_menu.add_separator()
    file_menu.add_command(label="Exit", command=do_exit)

    # ---- Settings menu (global communication config + connect/disconnect
    # for ALL displays at once) ----
    settings_btn = tk.Menubutton(main_menu, text="Settings", **menubtn_style)
    settings_btn.pack(side="left")
    settings_menu = tk.Menu(settings_btn, tearoff=0)
    settings_btn.config(menu=settings_menu)
    settings_menu.add_command(
        label=f"Global Communication Settings... (apply IP/Port to all {NUM_DISPLAYS})",
        command=open_global_comm_settings)
    settings_menu.add_separator()
    settings_menu.add_command(label=f"Connect All {NUM_DISPLAYS} Displays",
                               command=connect_all_displays)
    settings_menu.add_command(label=f"Disconnect All {NUM_DISPLAYS} Displays",
                               command=disconnect_all_displays)

    # ---- Help menu (About) - standard for any desktop application ----
    def show_about_dialog():
        win = tk.Toplevel(root)
        win.title("About HMI Panel")
        win.configure(bg=COL_PANEL_BG)
        win.resizable(False, False)
        win.transient(root)
        win.grab_set()
        w, h = 480, 360
        win.geometry(f"{w}x{h}+{(screen_w - w) // 2}+{(screen_h - h) // 2}")

        tk.Label(win, text="HMI PANEL", bg=COL_PANEL_BG, fg=COL_WHITE,
                 font=("Segoe UI", 20, "bold")).pack(pady=(20, 4))
        tk.Label(win, text=f"{NUM_DISPLAYS}-Display Modbus TCP Monitor",
                 bg=COL_PANEL_BG, fg=COL_MUTED, font=("Segoe UI", 11)).pack()
        tk.Frame(win, bg=COL_ACCENT_BLUE, height=2).pack(fill="x", padx=60, pady=14)

        info_lines = [
            "Screens: Live Display, Alarms, Report, Trends",
            "Live Display - hover the top of any panel for its menu",
            "Alarms - double-click or right-click a row to acknowledge it",
            "Report - configurable logging interval, filter, export PDF",
            "Trends - per-display charts with adjustable Y-axis limits",
            "",
            "Requires:  pip install pymodbus",
            "Optional:  pip install pillow   (for Trends screenshots)",
        ]
        for ln in info_lines:
            tk.Label(win, text=ln, bg=COL_PANEL_BG,
                     fg=COL_WHITE if ln and not ln.startswith("Requires") and not ln.startswith("Optional")
                     else COL_MUTED,
                     font=("Segoe UI", 9), anchor="w", justify="left"
                     ).pack(fill="x", padx=30, pady=1)

        tk.Button(win, text="Close", command=win.destroy, bg=COL_ACCENT_BLUE, fg="#ffffff",
                  activebackground=COL_ACCENT_BLUE_HOVER, activeforeground="#ffffff",
                  font=("Segoe UI", 10, "bold"), relief="flat", padx=20, pady=6,
                  cursor="hand2", bd=0).pack(pady=18)

    help_btn = tk.Menubutton(main_menu, text="Help", **menubtn_style)
    help_btn.pack(side="left")
    help_menu = tk.Menu(help_btn, tearoff=0)
    help_btn.config(menu=help_menu)
    help_menu.add_command(label="About HMI Panel...", command=show_about_dialog)

    # ---- Prominent one-click Connect All / Disconnect All buttons,
    # right on the bar - styled like ModSim Pro's "Start Server" /
    # toolbar buttons (blue accent, hover to lighter blue) ----
    tk.Button(main_menu, text="\u25b6  Connect All", command=connect_all_displays,
              bg=COL_ACCENT_BLUE, fg="#ffffff", activebackground=COL_ACCENT_BLUE_HOVER,
              activeforeground="#ffffff", font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=(10, 4), pady=4)
    tk.Button(main_menu, text="\u25a0  Disconnect All", command=disconnect_all_displays,
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=4, pady=4)

    # ---- Alarms button with a live unacknowledged-count badge - opens
    # the full-screen alarm / event-log window (see section 3 below). ----
    live_alarms_btn = tk.Button(main_menu, text="\u26a0 ALARMS", command=lambda: show_screen("alarm"),
                                 bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
                                 activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
                                 relief="flat", padx=12, pady=5, cursor="hand2", bd=0)
    live_alarms_btn.pack(side="left", padx=4, pady=4)

    tk.Button(main_menu, text="\U0001f4c4 REPORT", command=lambda: show_screen("report"),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=4, pady=4)

    tk.Button(main_menu, text="\U0001f4c8 TRENDS", command=lambda: show_screen("trends"),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=4, pady=4)

    tk.Button(main_menu, text="\U0001f4cb AUDIT TRAIL", command=lambda: show_screen("audit"),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=4, pady=4)

    tk.Label(main_menu, text=f"HMI PANEL - {NUM_DISPLAYS} DISPLAY MODBUS TCP MONITOR "
                              f"({screen_w}x{screen_h})",
             bg=COL_TOPBAR_BG, fg=COL_WHITE, font=("Segoe UI", 12, "bold")
             ).pack(side="left", padx=20)

    live_clock_label = tk.Label(main_menu, text="", bg=COL_TOPBAR_BG, fg=COL_MUTED,
                                 font=("Segoe UI", 10, "bold"))
    live_clock_label.pack(side="right", padx=14)

    def tick_live_clock():
        try:
            live_clock_label.config(text=datetime.datetime.now().strftime("%Y-%m-%d   %H:%M:%S"))
        except Exception:
            pass
        root.after(1000, tick_live_clock)

    # ------------------------------------------------------------------
    # Content grid - NUM_DISPLAYS panels tiled GRID_ROWS x GRID_COLS,
    # filling all remaining screen space with NO scrolling. The empty
    # panel frames are created immediately (cheap - just Frame widgets)
    # so the grid layout is correct right away; the actual HMIApp
    # content for each one is built progressively below (see
    # build_next_panel) so this never blocks the window from opening.
    # ------------------------------------------------------------------
    content = tk.Frame(live_screen, bg=COL_BG_OUTER)
    content.pack(side="top", fill="both", expand=True)
    for c in range(GRID_COLS):
        content.grid_columnconfigure(c, weight=1, uniform="col")
    for r in range(GRID_ROWS):
        content.grid_rowconfigure(r, weight=1, uniform="row")

    panel_frames = {}
    for i in range(1, NUM_DISPLAYS + 1):
        row = (i - 1) // GRID_COLS
        col = (i - 1) % GRID_COLS
        panel = tk.Frame(content, bg=COL_BG_OUTER, highlightbackground=COL_PANEL_BORDER,
                          highlightthickness=1)
        panel.grid(row=row, column=col, sticky="nsew", padx=3, pady=3)
        panel_frames[i] = panel

    pending_panel_indices = list(range(1, NUM_DISPLAYS + 1))

    # How many panels to construct per idle tick. Each panel is only a
    # few cheap Frame/Label/Canvas widgets - no network I/O happens here,
    # that is entirely on each panel's own background worker thread - so
    # building more than one per tick is still fast enough to never make
    # a screen redraw or button click feel stuck, while filling all 12
    # panels visibly faster than the old 1-per-20ms pace.
    PANELS_PER_TICK = 2
    PANEL_TICK_MS = 10

    def build_next_panel():
        if not pending_panel_indices:
            return
        for _ in range(PANELS_PER_TICK):
            if not pending_panel_indices:
                break
            i = pending_panel_indices.pop(0)
            panel = panel_frames[i]
            # A problem building ONE panel (bad config file, odd data,
            # etc.) must never stop the other panels - or the app
            # itself - from opening.
            try:
                app = HMIApp(panel, config_suffix=f"display{i}",
                             default_title_text=f"Sampling-{i} (E)",
                             slave_id_default=i,   # Display 1->Slave ID 1, Display 2->2, ...
                             font_scale=font_scale,
                             stagger_delay_ms=0,
                             alarm_manager=alarm_manager,
                             audit_trail=audit_trail)
                apps.append(app)
                apps_by_index[i] = app
                save_sub.add_command(label=f"Display {i}", command=app.save_config_as)
                load_sub.add_command(label=f"Display {i}", command=app.load_config_from_file)
            except Exception:
                traceback.print_exc()
                tk.Label(panel, text=f"Display {i} failed to load - see console",
                         bg="#330000", fg="#ff8888", font=("Segoe UI", 10, "bold"),
                         wraplength=panel_w - 20, justify="left").pack(fill="both", expand=True)
        # Force this batch onto the screen right away instead of waiting
        # for Tk's own idle cycle, so panels visibly appear as they are
        # built rather than all popping in together at the very end.
        try:
            content.update_idletasks()
        except Exception:
            pass
        # Small delay between batches - keeps every tick short so the UI
        # (whichever screen is showing) never freezes while all 12
        # panels come up, unlike building them all synchronously.
        root.after(PANEL_TICK_MS, build_next_panel)

    def open_live_display():
        # Most of the time, by the point the operator actually presses
        # LIVE DISPLAY, all 12 panels are already built (they build in
        # the background while the start menu is showing) and this just
        # raises the screen instantly. But if it's pressed very soon
        # after startup, some panels may still be pending - show the
        # loading overlay and poll every 100ms until the grid is fully
        # ready, THEN raise the Live Display screen, instead of raising
        # a screen with some panels still visibly empty.
        if not pending_panel_indices:
            show_screen("live")
            return
        show_loading("LIVE DISPLAY", "Preparing panels")

        def _wait_for_panels():
            if not pending_panel_indices:
                hide_loading()
                show_screen("live")
                return
            root.after(100, _wait_for_panels)

        _wait_for_panels()

    # ------------------------------------------------------------------
    # Global mouse-motion watcher: shows a panel's configuration menu
    # bar only while the cursor is near the TOP of that panel. Panel
    # screen geometry is cached and refreshed only a few times a second
    # (instead of calling winfo_rootx/rooty/width/height on every single
    # pixel of mouse movement, which is what caused the sluggishness) -
    # the motion handler itself now only does cheap arithmetic.
    # ------------------------------------------------------------------
    panel_geom_cache = {}

    def refresh_panel_geom_cache():
        if screen_state["current"] == "live":
            for a in apps:
                try:
                    panel_geom_cache[a] = (a.root.winfo_rootx(), a.root.winfo_rooty(),
                                            a.root.winfo_width(), a.root.winfo_height())
                except tk.TclError:
                    pass
        root.after(150, refresh_panel_geom_cache)

    def on_global_motion(event):
        if screen_state["current"] != "live":
            return
        try:
            x, y = event.x_root, event.y_root
            for a in apps:
                geom = panel_geom_cache.get(a)
                if not geom:
                    continue
                px, py, pw, ph = geom
                inside_panel = (px <= x <= px + pw) and (py <= y <= py + ph)
                near_top = inside_panel and (y - py) <= HOVER_ZONE_PX
                if near_top:
                    a.show_menu()
                elif a.menu_visible:
                    a.hide_menu()
        except Exception:
            pass   # never let the mouse-motion watcher take the app down

    root.bind_all("<Motion>", on_global_motion)
    # NOTE: intentionally no Escape-to-exit binding - this software should
    # never close itself on a stray keypress. The ONLY way to close it is
    # a deliberate Exit action, which also asks for confirmation.

    pump_loading()

    # ==================================================================
    # 3) ALARM / EVENT LOG SCREEN - full-screen, opened only when the
    #    operator presses the ALARMS button (menu screen or live-display
    #    top bar). Styled like a classic SCADA alarm banner:
    #      - ACTIVE ALARMS pane: alarms that are LIVE right now (display
    #        connected AND reading out of limits). Unacknowledged ones
    #        are shown in a BRIGHT colour; once acknowledged they drop
    #        to a dim colour but stay listed here (never in the Event
    #        Log) for as long as they remain live.
    #      - EVENT LOG pane: CLOSED alarms only - a still-live alarm
    #        (acknowledged or not) never appears here. An alarm is
    #        closed one of two ways: (1) NORMAL - the reading came back
    #        within limits while connected, or (2) DISCONNECTED - the
    #        display went offline while the alarm was still active, in
    #        which case the disconnect date/time is written into the
    #        Ack/Disconnect Date-Time column and Status reads
    #        "DISCONNECTED". Either way the row shows date/time raised,
    #        PV at raise, PV at close, and total duration - permanent,
    #        nothing here is ever deleted automatically.
    #    A 5-second beep sounds automatically (AlarmManager.trigger_beep)
    #    the instant any NEW alarm is raised, on all screens - it is not
    #    tied to this screen being open.
    # ==================================================================
    alarm_top = tk.Frame(alarm_screen, bg=COL_TOPBAR_BG, height=MAIN_MENU_HEIGHT,
                          highlightbackground=COL_PANEL_BORDER, highlightthickness=1)
    alarm_top.pack(side="top", fill="x")
    tk.Frame(alarm_screen, bg=COL_ALARM_BRIGHT_RED, height=2).pack(side="top", fill="x")

    tk.Button(alarm_top, text="\u2190 Back", command=lambda: back_from_alarm(),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=(10, 4), pady=4)
    tk.Button(alarm_top, text="\u2302 Menu", command=lambda: show_screen("menu"),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=4, pady=4)

    tk.Label(alarm_top, text="ALARM  /  EVENT LOG", bg=COL_TOPBAR_BG, fg=COL_WHITE,
             font=("Segoe UI", 13, "bold")).pack(side="left", padx=20)

    def ack_alarm_ids(alarm_ids):
        for aid in alarm_ids:
            alarm_manager.acknowledge(aid)
            audit_trail.log("ALARM", aid.split(":", 1)[0] if ":" in aid else aid,
                             "Alarm acknowledged", aid)
        refresh_alarm_screen(True)

    def ack_selected():
        sel = active_tree.selection()
        if not sel:
            messagebox.showinfo("Acknowledge", "Select one or more alarms in the "
                                                 "ACTIVE ALARMS list first (click a row, "
                                                 "Ctrl+click to select more than one).")
            return
        ack_alarm_ids(sel)

    def ack_all():
        audit_trail.log("ALARM", "ALL", "Acknowledge All alarms", "")
        alarm_manager.acknowledge_all()
        refresh_alarm_screen(True)

    tk.Button(alarm_top, text="Acknowledge Selected", command=ack_selected,
              bg=COL_ACCENT_BLUE, fg="#ffffff", activebackground=COL_ACCENT_BLUE_HOVER,
              activeforeground="#ffffff", font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="right", padx=(4, 10), pady=4)
    tk.Button(alarm_top, text="Acknowledge All", command=ack_all,
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="right", padx=4, pady=4)

    active_count_label = tk.Label(alarm_top, text="ACTIVE ALARMS: 0   UNACKNOWLEDGED: 0",
                                   bg=COL_TOPBAR_BG, fg=COL_WHITE,
                                   font=("Segoe UI", 10, "bold"))
    active_count_label.pack(side="right", padx=14)

    status_bar = tk.Frame(alarm_screen, bg=COL_TOPBAR_BG, height=26,
                           highlightbackground=COL_PANEL_BORDER, highlightthickness=1)
    status_bar.pack(side="bottom", fill="x")
    status_bar_label = tk.Label(status_bar, text="Last updated: -",
                                 bg=COL_TOPBAR_BG, fg=COL_MUTED, font=("Segoe UI", 9),
                                 anchor="w")
    status_bar_label.pack(side="left", padx=10, pady=3)

    alarm_body = tk.Frame(alarm_screen, bg=COL_BG_OUTER)
    alarm_body.pack(side="top", fill="both", expand=True, padx=8, pady=8)

    tk.Label(alarm_body,
             text="ACTIVE ALARMS  (bright = unacknowledged, dim = acknowledged)  -  "
                  "click a row to select it, double-click or right-click to "
                  "acknowledge just that one",
             bg=COL_BG_OUTER, fg=COL_MUTED, font=("Segoe UI", 10, "bold"), anchor="w"
             ).pack(side="top", fill="x", pady=(0, 3))

    # ---- ACTIVE ALARMS pane ----
    active_cols = ("slno", "date", "time", "display", "param", "type", "value", "setpoint",
                   "status", "duration")
    active_holder, active_tree = make_scrollable_tree(alarm_body, active_cols, height=10,
                                                        selectmode="extended")
    for col, txt, w in [("slno", "SL No", 55), ("date", "Date", 90), ("time", "Time", 80),
                         ("display", "Display", 160), ("param", "Parameter", 140),
                         ("type", "Type", 70), ("value", "PV Value", 90),
                         ("setpoint", "Setpoint", 90), ("status", "Status", 140),
                         ("duration", "Duration", 90)]:
        active_tree.heading(col, text=txt)
        active_tree.column(col, width=w, anchor="center" if col != "display" else "w")
    active_holder.pack(side="top", fill="both", expand=True, pady=(0, 10))

    active_tree.tag_configure("unack_high_bright", background=COL_ALARM_ROW_BG_UNACK,
                               foreground=COL_ALARM_BRIGHT_RED)
    active_tree.tag_configure("unack_high_dim", background=COL_ALARM_ROW_BG_UNACK,
                               foreground=COL_WHITE)
    active_tree.tag_configure("unack_low_bright", background=COL_ALARM_ROW_BG_UNACK,
                               foreground=COL_ALARM_BRIGHT_YELLOW)
    active_tree.tag_configure("unack_low_dim", background=COL_ALARM_ROW_BG_UNACK,
                               foreground=COL_WHITE)
    active_tree.tag_configure("ack_high", background=COL_ALARM_ROW_BG_ACK,
                               foreground=COL_ALARM_DIM_RED)
    active_tree.tag_configure("ack_low", background=COL_ALARM_ROW_BG_ACK,
                               foreground=COL_ALARM_DIM_YELLOW)

    # Double-click a row -> acknowledge just that one alarm.
    def on_active_double_click(event):
        row_iid = active_tree.identify_row(event.y)
        if row_iid:
            ack_alarm_ids([row_iid])
    active_tree.bind("<Double-1>", on_active_double_click)

    # Right-click a row -> small context menu with a per-alarm
    # "Acknowledge This Alarm" option (also selects the row first, so
    # right-clicking always acts on the alarm under the cursor).
    active_ctx_menu = tk.Menu(active_tree, tearoff=0, bg=COL_MENUBAR_BG, fg=COL_WHITE,
                               activebackground=COL_ACCENT_BLUE, activeforeground="#ffffff")

    def on_active_right_click(event):
        row_iid = active_tree.identify_row(event.y)
        if not row_iid:
            return
        active_tree.selection_set(row_iid)
        active_ctx_menu.delete(0, "end")
        active_ctx_menu.add_command(label="Acknowledge This Alarm",
                                     command=lambda: ack_alarm_ids([row_iid]))
        active_ctx_menu.tk_popup(event.x_root, event.y_root)
    active_tree.bind("<Button-3>", on_active_right_click)

    # ---- EVENT LOG pane - one row per CLOSED alarm occurrence only.
    # A still-live alarm (acknowledged or not) NEVER appears here - it
    # only shows up once it is closed, either by returning to NORMAL or
    # by its display going offline (DISCONNECTED). Columns: Date, Time,
    # Display, Parameter, Alarm Type, PV Value (at raise), Ack/Disc.
    # Date-Time, PV Value (at ack/disconnect), Alarm Status, Duration.
    log_header_row = tk.Frame(alarm_body, bg=COL_BG_OUTER)
    log_header_row.pack(side="top", fill="x", pady=(0, 3))
    tk.Label(log_header_row,
             text="EVENT LOG  (closed alarms only - returned to NORMAL, or "
                  "DISCONNECTED - kept forever)",
             bg=COL_BG_OUTER, fg=COL_MUTED, font=("Segoe UI", 10, "bold"), anchor="w"
             ).pack(side="left")
    tk.Button(log_header_row, text="\U0001f4c4 Export PDF", command=lambda: export_event_log_pdf(),
              bg="#1f6f3f", fg="#ffffff", activebackground="#26884d",
              activeforeground="#ffffff", font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=3, cursor="hand2", bd=0
              ).pack(side="right")

    log_cols = ("slno", "date", "time", "display", "param", "type", "pv_raise",
                "ack_datetime", "pv_ack", "status", "duration")
    log_holder, log_tree = make_scrollable_tree(alarm_body, log_cols, height=10,
                                                 selectmode="browse")
    for col, txt, w in [("slno", "SL No", 55), ("date", "Date", 90), ("time", "Time", 80),
                         ("display", "Display", 150), ("param", "Parameter", 130),
                         ("type", "Type", 60), ("pv_raise", "PV Value (Raised)", 110),
                         ("ack_datetime", "Ack / Disconnect Date-Time", 170),
                         ("pv_ack", "PV Value (Ack/Disc.)", 120), ("status", "Status", 130),
                         ("duration", "Duration", 90)]:
        log_tree.heading(col, text=txt)
        log_tree.column(col, width=w, anchor="center" if col != "display" else "w")
    log_holder.pack(side="top", fill="both", expand=True)

    def export_event_log_pdf():
        closed = alarm_manager.get_closed_snapshot(500)
        if not closed:
            messagebox.showinfo("Export PDF", "The Event Log is empty - nothing to export yet.")
            return
        default_name = f"HMI_Alarm_EventLog_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile=default_name,
                                             filetypes=[("PDF files", "*.pdf")])
        if not path:
            return
        headers = ["SL", "Date", "Time", "Display", "Parameter", "Type", "PV (Raised)",
                   "Ack / Disconnect Date-Time", "PV (Ack/Disc.)", "Status", "Duration"]
        units = [""] * len(headers)
        widths = [26, 60, 46, 96, 92, 40, 62, 108, 76, 76, 60]
        table_rows = []
        row_colors = []
        # Row colour tells the story at a glance: pink = HIGH alarm that
        # returned to normal, pale yellow = LOW alarm that returned to
        # normal, grey = the display disconnected while the alarm was
        # still active (matches the on-screen ACTIVE/EVENT LOG colours).
        for sl, occ in enumerate(reversed(closed), start=1):
            status = AlarmManager.status_text(occ)
            ack_dt = f"{occ['ack_date']} {occ['ack_time']}" if occ["ack_date"] else ""
            table_rows.append([sl, occ["raised_date"], occ["raised_time"], occ["display"],
                                occ["param"], occ["kind"], occ["pv_raise"], ack_dt,
                                occ["pv_ack"], status, AlarmManager.format_duration(occ)])
            if status == "DISCONNECTED":
                row_colors.append((0.88, 0.88, 0.88))
            elif occ["kind"] == "HIGH":
                row_colors.append((0.98, 0.82, 0.82))
            else:
                row_colors.append((0.99, 0.93, 0.72))
        info_lines = [
            "Displays: All",
            f"Total closed alarms: {len(closed)}   "
            "(NORMAL = returned within limits, DISCONNECTED = display went offline while active)",
        ]
        try:
            export_table_to_pdf(path, "HMI PANEL ALARM EVENT LOG", info_lines,
                                 headers, widths, table_rows, units=units,
                                 row_colors=row_colors, orientation="landscape",
                                 title_font_size=15)
            audit_trail.log("REPORT", "ALL", "Exported Alarm Event Log PDF", path)
            show_export_done_dialog("Event Log", path)
        except Exception as e:
            traceback.print_exc()
            messagebox.showerror("Export PDF", f"Could not export PDF:\n{e}")



    log_tree.tag_configure("log_normal", foreground=COL_ALARM_NORMAL_TEXT)
    log_tree.tag_configure("log_disconnected", foreground=COL_MUTED)

    # Tracks what the Event Log tree currently shows, so the 600ms blink
    # tick (below) can skip rebuilding these ~500 rows on every single
    # tick - that full delete+reinsert only actually needs to happen
    # when an alarm has newly closed, or the screen has just been
    # opened. Skipping the other ~9 out of 10 ticks removes a chunk of
    # avoidable Treeview work that was competing with screen switching.
    alarm_log_render_state = {"last_occ_id": -1}

    def refresh_alarm_screen(blink_on=True, force=False):
        try:
            # ---- Active alarms - preserve the current selection across
            # this periodic rebuild, otherwise a row the operator just
            # clicked gets deselected on the very next refresh tick and
            # it looks like selecting an alarm "doesn't work". ----
            prior_selection = set(active_tree.selection())

            active = alarm_manager.get_active_snapshot()
            active.sort(key=lambda o: (o["raised_date"], o["raised_time"]), reverse=True)
            active_tree.delete(*active_tree.get_children())
            live_ids = set()
            for sl, occ in enumerate(active, start=1):
                live_ids.add(occ["alarm_id"])
                status = AlarmManager.status_text(occ)
                kind = occ["kind"]
                if occ["acked"]:
                    tag = "ack_high" if kind == "HIGH" else "ack_low"
                else:
                    if kind == "HIGH":
                        tag = "unack_high_bright" if blink_on else "unack_high_dim"
                    else:
                        tag = "unack_low_bright" if blink_on else "unack_low_dim"
                active_tree.insert(
                    "", "end", iid=occ["alarm_id"],
                    values=(sl, occ["raised_date"], occ["raised_time"], occ["display"],
                            occ["param"], kind, occ["last_pv"], occ["setpoint_text"],
                            status, AlarmManager.format_duration(occ)),
                    tags=(tag,))
            keep_selected = [iid for iid in prior_selection if iid in live_ids]
            if keep_selected:
                active_tree.selection_set(keep_selected)

            unack_n = sum(1 for o in active if not o["acked"])
            active_count_label.config(
                text=f"ACTIVE ALARMS: {len(active)}   UNACKNOWLEDGED: {unack_n}")

            # ---- Event log - CLOSED occurrences only, newest first.
            # This list only ever changes when an alarm actually closes,
            # which is far less often than the 600ms blink tick that
            # drives this function - so skip the (comparatively
            # expensive) full delete+reinsert of ~500 rows unless the
            # underlying data has actually changed, or the screen was
            # just opened (force=True). ----
            newest = alarm_manager.closed_log[-1]["occ_id"] if alarm_manager.closed_log else None
            if force or newest != alarm_log_render_state["last_occ_id"]:
                alarm_log_render_state["last_occ_id"] = newest
                closed = alarm_manager.get_closed_snapshot(500)
                log_tree.delete(*log_tree.get_children())
                for sl, occ in enumerate(reversed(closed), start=1):
                    status = AlarmManager.status_text(occ)   # "NORMAL" or "DISCONNECTED"
                    tag = "log_disconnected" if status == "DISCONNECTED" else "log_normal"
                    ack_dt = f"{occ['ack_date']} {occ['ack_time']}" if occ["ack_date"] else ""
                    log_tree.insert(
                        "", "end",
                        values=(sl, occ["raised_date"], occ["raised_time"], occ["display"],
                                occ["param"], occ["kind"], occ["pv_raise"], ack_dt,
                                occ["pv_ack"], status, AlarmManager.format_duration(occ)),
                        tags=(tag,))
            else:
                closed = alarm_manager.get_closed_snapshot(500)

            status_bar_label.config(
                text=f"Last updated: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
                     f"    |    Active Alarms: {len(active)}    |    "
                     f"Unacknowledged: {unack_n}    |    Event Log Entries: {len(closed)}")
        except Exception:
            traceback.print_exc()

    alarm_blink = {"on": True}

    def alarm_screen_tick():
        try:
            if screen_state["current"] == "alarm":
                alarm_blink["on"] = not alarm_blink["on"]
                refresh_alarm_screen(alarm_blink["on"])
        except Exception:
            traceback.print_exc()
        root.after(600, alarm_screen_tick)

    def alarm_badge_tick():
        try:
            n = alarm_manager.unacknowledged_count()
            if n > 0:
                live_alarms_btn.config(text=f"\u26a0 ALARMS ({n})", bg=COL_ALARM_BRIGHT_RED,
                                        activebackground=COL_ALARM_BRIGHT_RED)
            else:
                live_alarms_btn.config(text="\u26a0 ALARMS", bg=COL_MENUBAR_BG,
                                        activebackground="#3d434c")
            active_n = alarm_manager.active_count()
            sub_text = f"{active_n} active ({n} unack)" if active_n else "0 active"
            menu_alarm_btn.config(
                text=f"\u26a0\nALARMS\n{sub_text}",
                bg=(COL_ALARM_BRIGHT_RED if n > 0 else COL_MENUBAR_BG),
                activebackground=(COL_ALARM_BRIGHT_RED if n > 0 else COL_MENUBAR_BG))
        except Exception:
            traceback.print_exc()
        root.after(700, alarm_badge_tick)

    pump_loading()

    # ==================================================================
    # 4) REPORT SCREEN - full-screen data-logging report, opened from
    #    the REPORT button on the start menu (and the Live Display top
    #    bar). Periodically snapshots every display's current TEMP/RH/DP
    #    live values plus their Low/High setpoints, with date and time,
    #    so the operator can review history, filter it by display and
    #    date range, and export it to PDF.
    # ==================================================================
    report_log = []                              # every snapshot row ever captured
    MAX_REPORT_LOG_ROWS = 100000   # bounds memory for long-term continuous logging
    report_state = {"interval_minutes": 15, "auto": False, "last_log_at": "-"}
    report_filter = {"display": "All", "from_dt": "", "to_dt": ""}
    report_timer = {"job": None}

    report_top = tk.Frame(report_screen, bg=COL_TOPBAR_BG, height=MAIN_MENU_HEIGHT,
                           highlightbackground=COL_PANEL_BORDER, highlightthickness=1)
    report_top.pack(side="top", fill="x")
    report_top.pack_propagate(False)
    tk.Frame(report_screen, bg=COL_ACCENT_BLUE, height=ACCENT_LINE_HEIGHT).pack(side="top", fill="x")

    tk.Button(report_top, text="\u2190 Back", command=lambda: back_from_report(),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=(10, 4), pady=4)
    tk.Button(report_top, text="\u2302 Menu", command=lambda: show_screen("menu"),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=4, pady=4)
    tk.Label(report_top, text="REPORT  /  DATA LOG", bg=COL_TOPBAR_BG, fg=COL_WHITE,
             font=("Segoe UI", 13, "bold")).pack(side="left", padx=20)

    report_status_top_label = tk.Label(report_top, text="Auto logging: OFF",
                                        bg=COL_TOPBAR_BG, fg=COL_MUTED,
                                        font=("Segoe UI", 10, "bold"))
    report_status_top_label.pack(side="right", padx=14)

    # ---- Controls row: logging interval + manual/auto logging ----
    controls_row = tk.Frame(report_screen, bg=COL_BG_OUTER)
    controls_row.pack(side="top", fill="x", padx=8, pady=(8, 4))

    tk.Label(controls_row, text="Logging Interval:", bg=COL_BG_OUTER, fg=COL_WHITE,
             font=("Segoe UI", 10, "bold")).pack(side="left", padx=(4, 6))

    interval_var = tk.StringVar(value="15")
    interval_spin = tk.Spinbox(controls_row, from_=1, to=1440, width=6,
                                textvariable=interval_var, font=("Segoe UI", 10),
                                bg=COL_MENUBAR_BG, fg=COL_WHITE, buttonbackground=COL_MENUBAR_BG,
                                relief="flat", justify="center")
    interval_spin.pack(side="left", padx=(0, 6))

    interval_unit_var = tk.StringVar(value="Minutes")
    interval_unit_combo = ttk.Combobox(controls_row, textvariable=interval_unit_var,
                                        values=["Minutes", "Hours"], state="readonly",
                                        width=9, font=("Segoe UI", 10))
    interval_unit_combo.pack(side="left", padx=(0, 10))

    tk.Button(controls_row, text="Apply Interval", command=lambda: apply_interval(),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=4, cursor="hand2", bd=0
              ).pack(side="left", padx=(0, 14))

    tk.Button(controls_row, text="Log Now", command=lambda: log_now(),
              bg=COL_ACCENT_BLUE, fg="#ffffff", activebackground=COL_ACCENT_BLUE_HOVER,
              activeforeground="#ffffff", font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=4, cursor="hand2", bd=0
              ).pack(side="left", padx=(0, 10))

    auto_log_btn = tk.Button(controls_row, text="Start Auto Logging",
                              command=lambda: toggle_auto_logging(),
                              bg=COL_ACCENT_BLUE, fg="#ffffff", activebackground=COL_ACCENT_BLUE_HOVER,
                              activeforeground="#ffffff", font=("Segoe UI", 9, "bold"),
                              relief="flat", padx=10, pady=4, cursor="hand2", bd=0)
    auto_log_btn.pack(side="left", padx=(0, 10))

    # ---- Filter row ----
    filter_row = tk.Frame(report_screen, bg=COL_BG_OUTER)
    filter_row.pack(side="top", fill="x", padx=8, pady=(0, 6))

    tk.Label(filter_row, text="Display:", bg=COL_BG_OUTER, fg=COL_WHITE,
             font=("Segoe UI", 10, "bold")).pack(side="left", padx=(4, 6))
    report_display_var = tk.StringVar(value="All")
    report_display_combo = ttk.Combobox(filter_row, textvariable=report_display_var,
                                         values=["All"], state="readonly", width=22,
                                         font=("Segoe UI", 10))
    report_display_combo.pack(side="left", padx=(0, 14))

    tk.Label(filter_row, text="From Date (DD-MM-YYYY):", bg=COL_BG_OUTER, fg=COL_WHITE,
             font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 6))
    from_date_entry = tk.Entry(filter_row, width=11, font=("Segoe UI", 10),
                                bg=COL_MENUBAR_BG, fg=COL_WHITE, insertbackground=COL_WHITE,
                                relief="flat", justify="center")
    from_date_entry.pack(side="left", padx=(0, 4))
    tk.Label(filter_row, text="Time (HH:MM):", bg=COL_BG_OUTER, fg=COL_WHITE,
             font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 4))
    from_time_entry = tk.Entry(filter_row, width=6, font=("Segoe UI", 10),
                                bg=COL_MENUBAR_BG, fg=COL_WHITE, insertbackground=COL_WHITE,
                                relief="flat", justify="center")
    from_time_entry.pack(side="left", padx=(0, 12))

    tk.Label(filter_row, text="To Date (DD-MM-YYYY):", bg=COL_BG_OUTER, fg=COL_WHITE,
             font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 6))
    to_date_entry = tk.Entry(filter_row, width=11, font=("Segoe UI", 10),
                              bg=COL_MENUBAR_BG, fg=COL_WHITE, insertbackground=COL_WHITE,
                              relief="flat", justify="center")
    to_date_entry.pack(side="left", padx=(0, 4))
    tk.Label(filter_row, text="Time (HH:MM):", bg=COL_BG_OUTER, fg=COL_WHITE,
             font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 4))
    to_time_entry = tk.Entry(filter_row, width=6, font=("Segoe UI", 10),
                              bg=COL_MENUBAR_BG, fg=COL_WHITE, insertbackground=COL_WHITE,
                              relief="flat", justify="center")
    to_time_entry.pack(side="left", padx=(0, 14))

    # Pre-fill both Date/Time pairs with "right now" so the fields are
    # never blank when the screen first opens - the operator only needs
    # to edit whichever side of the range they actually want to change.
    _now_prefill = datetime.datetime.now()
    from_date_entry.insert(0, _now_prefill.strftime("%d-%m-%Y"))
    from_time_entry.insert(0, "00:00")
    to_date_entry.insert(0, _now_prefill.strftime("%d-%m-%Y"))
    to_time_entry.insert(0, _now_prefill.strftime("%H:%M"))

    tk.Button(filter_row, text="Apply Filter", command=lambda: apply_report_filter(),
              bg=COL_ACCENT_BLUE, fg="#ffffff", activebackground=COL_ACCENT_BLUE_HOVER,
              activeforeground="#ffffff", font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=4, cursor="hand2", bd=0
              ).pack(side="left", padx=(0, 6))
    tk.Button(filter_row, text="Clear Filter", command=lambda: clear_report_filter(),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=4, cursor="hand2", bd=0
              ).pack(side="left", padx=(0, 14))
    tk.Button(filter_row, text="\U0001f4c4 Export PDF", command=lambda: export_report_pdf(),
              bg="#1f6f3f", fg="#ffffff", activebackground="#26884d",
              activeforeground="#ffffff", font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=4, cursor="hand2", bd=0
              ).pack(side="right", padx=(0, 10))

    # ---- Status bar (packed BEFORE the expanding table so it reserves
    # its strip at the bottom instead of being squeezed out) ----
    report_status_bar = tk.Frame(report_screen, bg=COL_TOPBAR_BG, height=26,
                                  highlightbackground=COL_PANEL_BORDER, highlightthickness=1)
    report_status_bar.pack(side="bottom", fill="x")
    report_status_bar_label = tk.Label(report_status_bar, text="No data logged yet.",
                                        bg=COL_TOPBAR_BG, fg=COL_MUTED, font=("Segoe UI", 9),
                                        anchor="w")
    report_status_bar_label.pack(side="left", padx=10, pady=3)

    # ---- Report table ----
    report_body = tk.Frame(report_screen, bg=COL_BG_OUTER)
    report_body.pack(side="top", fill="both", expand=True, padx=8, pady=(0, 8))

    report_cols = ("slno", "date", "time", "display", "temp", "temp_low", "temp_high",
                   "rh", "rh_low", "rh_high", "dp", "dp_low", "dp_high")
    report_col_default_text = {
        "slno": "SL No", "date": "Date", "time": "Time", "display": "Display",
        "temp": "Temp", "temp_low": "Temp Low", "temp_high": "Temp High",
        "rh": "RH", "rh_low": "RH Low", "rh_high": "RH High",
        "dp": "DP", "dp_low": "DP Low", "dp_high": "DP High",
    }
    report_holder, report_tree = make_scrollable_tree(report_body, report_cols, height=18,
                                                        selectmode="browse")
    for col, txt, w in [("slno", "SL No", 55), ("date", "Date", 90), ("time", "Time", 80),
                         ("display", "Display", 170),
                         ("temp", "Temp", 80), ("temp_low", "Temp Low", 85),
                         ("temp_high", "Temp High", 88), ("rh", "RH", 80),
                         ("rh_low", "RH Low", 80), ("rh_high", "RH High", 82),
                         ("dp", "DP", 80), ("dp_low", "DP Low", 80), ("dp_high", "DP High", 82)]:
        report_tree.heading(col, text=txt)
        report_tree.column(col, width=w, anchor="center" if col != "display" else "w")
    report_holder.pack(side="top", fill="both", expand=True)

    # ---- Logic ----
    def report_selected_app():
        """The one HMIApp matching the current display filter, or None
        if the filter is "All" (or nothing is selected yet)."""
        name = report_filter["display"]
        if not name or name == "All":
            return None
        for a in apps:
            if a.config["labels"].get("title", a.default_title_text) == name:
                return a
        return None

    def get_report_param_labels():
        """(name, unit) for TEMP/RH/DP - from the selected display's own
        screen labels if one specific display is chosen, otherwise
        generic names (since different displays can use different
        custom names/units)."""
        app = report_selected_app()
        if app is not None:
            labels = app.config["labels"]
            return {
                "temp": (labels.get("temp_name", "TEMP") or "TEMP", labels.get("temp_unit", "")),
                "rh": (labels.get("rh_name", "RH") or "RH", labels.get("rh_unit", "")),
                "dp": (labels.get("dp_name", "DP") or "DP", labels.get("dp_unit", "")),
            }
        return {"temp": ("Temp", ""), "rh": ("RH", ""), "dp": ("DP", "")}

    def apply_report_column_labels():
        labels_map = get_report_param_labels()
        t_name, _ = labels_map["temp"]
        r_name, _ = labels_map["rh"]
        d_name, _ = labels_map["dp"]
        report_tree.heading("temp", text=t_name)
        report_tree.heading("temp_low", text=f"{t_name} Low")
        report_tree.heading("temp_high", text=f"{t_name} High")
        report_tree.heading("rh", text=r_name)
        report_tree.heading("rh_low", text=f"{r_name} Low")
        report_tree.heading("rh_high", text=f"{r_name} High")
        report_tree.heading("dp", text=d_name)
        report_tree.heading("dp_low", text=f"{d_name} Low")
        report_tree.heading("dp_high", text=f"{d_name} High")

    def capture_report_snapshot():
        date_s, time_s, _ = AlarmManager._now()
        for app in apps:
            try:
                cfg = app.config

                def gv(key, _app=app, _cfg=cfg):
                    v = _app.last_values.get(key)
                    if v is None:
                        return ""
                    dec = _cfg["addresses"].get(key, {}).get("decimals", 1)
                    return f"{v:.{dec}f}"

                report_log.append({
                    "date": date_s, "time": time_s,
                    "display": cfg["labels"].get("title", app.default_title_text),
                    "connected": "Connected" if app.connected else "Disconnected",
                    "temp": gv("temp_live"), "temp_low": gv("temp_low"),
                    "temp_high": gv("temp_high"),
                    "rh": gv("rh_live"), "rh_low": gv("rh_low"), "rh_high": gv("rh_high"),
                    "dp": gv("dp_live"), "dp_low": gv("dp_low"), "dp_high": gv("dp_high"),
                })
            except Exception:
                traceback.print_exc()
        if len(report_log) > MAX_REPORT_LOG_ROWS:
            del report_log[:len(report_log) - MAX_REPORT_LOG_ROWS]
        report_state["last_log_at"] = f"{date_s} {time_s}"

    def parse_ddmmyyyy_hhmm(date_str, time_str, default_time):
        """DD-MM-YYYY + HH:MM (from the filter boxes) -> 'YYYY-MM-DD HH:MM'
        (sortable, matches how rows are stored) or None if the date text
        isn't valid."""
        date_str = (date_str or "").strip()
        if not date_str:
            return ""
        try:
            d = datetime.datetime.strptime(date_str, "%d-%m-%Y")
        except ValueError:
            return None
        time_str = (time_str or "").strip() or default_time
        try:
            t = datetime.datetime.strptime(time_str, "%H:%M")
        except ValueError:
            t = datetime.datetime.strptime(default_time, "%H:%M")
        return d.replace(hour=t.hour, minute=t.minute).strftime("%Y-%m-%d %H:%M")

    def get_filtered_report_rows():
        rows = report_log
        disp = report_filter["display"]
        if disp and disp != "All":
            rows = [r for r in rows if r["display"] == disp]
        fdt = report_filter.get("from_dt", "")
        tdt = report_filter.get("to_dt", "")
        if fdt or tdt:
            rows = [r for r in rows
                    if (not fdt or f"{r['date']} {r['time'][:5]}" >= fdt)
                    and (not tdt or f"{r['date']} {r['time'][:5]}" <= tdt)]
        return rows

    def refresh_report_display_options():
        names = ["All"] + sorted({a.config["labels"].get("title", a.default_title_text)
                                   for a in apps})
        current = report_display_var.get()
        report_display_combo["values"] = names
        if current not in names:
            report_display_var.set("All")

    def refresh_report_status_labels():
        auto_txt = (f"Auto logging: ON - every {report_state['interval_minutes']} min"
                    if report_state["auto"] else "Auto logging: OFF")
        report_status_top_label.config(text=auto_txt)

    def refresh_report_screen():
        refresh_report_display_options()
        apply_report_column_labels()
        rows = get_filtered_report_rows()
        report_tree.delete(*report_tree.get_children())
        for sl, r in enumerate(rows, start=1):
            report_tree.insert(
                "", "end",
                values=(sl, r["date"], r["time"], r["display"],
                        r["temp"], r["temp_low"], r["temp_high"],
                        r["rh"], r["rh_low"], r["rh_high"],
                        r["dp"], r["dp_low"], r["dp_high"]))
        report_status_bar_label.config(
            text=f"Total logged entries: {len(report_log)}    |    "
                 f"Showing (filtered): {len(rows)}    |    "
                 f"Last logged: {report_state.get('last_log_at', '-')}")
        refresh_report_status_labels()

    def schedule_next_log():
        if report_timer["job"] is not None:
            try:
                root.after_cancel(report_timer["job"])
            except Exception:
                pass
            report_timer["job"] = None
        if report_state["auto"]:
            interval_ms = max(1, report_state["interval_minutes"]) * 60000
            report_timer["job"] = root.after(interval_ms, auto_log_fire)

    def auto_log_fire():
        capture_report_snapshot()
        if screen_state["current"] == "report":
            refresh_report_screen()
        schedule_next_log()

    def apply_interval():
        try:
            val = max(1, int(float(interval_var.get())))
        except Exception:
            val = 15
        interval_var.set(str(val))
        unit = interval_unit_var.get()
        report_state["interval_minutes"] = val * (60 if unit == "Hours" else 1)
        if report_state["auto"]:
            schedule_next_log()
        refresh_report_status_labels()

    def log_now():
        capture_report_snapshot()
        refresh_report_screen()

    def toggle_auto_logging():
        report_state["auto"] = not report_state["auto"]
        if report_state["auto"]:
            auto_log_btn.config(text="Stop Auto Logging", bg=COL_ALARM_BRIGHT_RED,
                                 activebackground=COL_ALARM_BRIGHT_RED)
        else:
            auto_log_btn.config(text="Start Auto Logging", bg=COL_ACCENT_BLUE,
                                 activebackground=COL_ACCENT_BLUE_HOVER)
        schedule_next_log()
        refresh_report_status_labels()

    def apply_report_filter():
        report_filter["display"] = report_display_var.get() or "All"
        fd_raw = from_date_entry.get().strip()
        td_raw = to_date_entry.get().strip()
        from_dt = parse_ddmmyyyy_hhmm(fd_raw, from_time_entry.get(), "00:00")
        to_dt = parse_ddmmyyyy_hhmm(td_raw, to_time_entry.get(), "23:59")
        if from_dt is None or to_dt is None:
            messagebox.showerror("Invalid Date",
                                  "Please enter dates as DD-MM-YYYY (e.g. 15-07-2026) "
                                  "and times as HH:MM (e.g. 09:30).")
            return
        report_filter["from_dt"] = from_dt
        report_filter["to_dt"] = to_dt
        refresh_report_screen()

    def clear_report_filter():
        report_display_var.set("All")
        now = datetime.datetime.now()
        for e in (from_date_entry, to_date_entry):
            e.delete(0, "end")
            e.insert(0, now.strftime("%d-%m-%Y"))
        from_time_entry.delete(0, "end")
        from_time_entry.insert(0, "00:00")
        to_time_entry.delete(0, "end")
        to_time_entry.insert(0, now.strftime("%H:%M"))
        report_filter["display"] = "All"
        report_filter["from_dt"] = ""
        report_filter["to_dt"] = ""
        refresh_report_screen()

    def export_report_pdf():
        rows = get_filtered_report_rows()
        if not rows:
            messagebox.showinfo("Export PDF", "No rows to export - check your filters, "
                                                "or use Log Now / Start Auto Logging first.")
            return
        default_name = f"HMI_Report_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile=default_name,
                                             filetypes=[("PDF files", "*.pdf")])
        if not path:
            return
        labels_map = get_report_param_labels()
        t_name, t_unit = labels_map["temp"]
        r_name, r_unit = labels_map["rh"]
        d_name, d_unit = labels_map["dp"]
        headers = ["SL", "Date", "Time", "Display", t_name, f"{t_name} Lo", f"{t_name} Hi",
                   r_name, f"{r_name} Lo", f"{r_name} Hi", d_name, f"{d_name} Lo", f"{d_name} Hi"]
        units = ["", "", "", "", t_unit, t_unit, t_unit, r_unit, r_unit, r_unit,
                 d_unit, d_unit, d_unit]
        widths = [26, 58, 44, 70, 40, 38, 38, 40, 38, 38, 40, 38, 38]
        table_rows = []
        for sl, r in enumerate(rows, start=1):
            table_rows.append([sl, r["date"], r["time"], r["display"],
                                r["temp"], r["temp_low"], r["temp_high"],
                                r["rh"], r["rh_low"], r["rh_high"],
                                r["dp"], r["dp_low"], r["dp_high"]])
        info_lines = []
        sel_app = report_selected_app()
        if sel_app is not None:
            conn = sel_app.config["connection"]
            status = "CONNECTED" if sel_app.connected else "DISCONNECTED"
            info_lines.append(f"Display: {report_filter['display']}")
            info_lines.append(
                f"Connection: {conn['ip']}:{conn['port']} [{status}]      "
                f"Device Id (Slave Id): {conn.get('slave_id', sel_app.slave_id_default)}")
            info_lines.append(f"Modbus Register Type: {conn.get('register_type', 'Holding Register')}")
        else:
            info_lines.append(f"Displays: All ({len(apps)} configured)")
        info_lines.append(
            f"Date/time filter: From {report_filter['from_dt'] or '(none)'}   "
            f"To {report_filter['to_dt'] or '(none)'}")
        info_lines.append(
            f"Configured parameters: {t_name} ({t_unit or '-'}),  {r_name} ({r_unit or '-'}),  "
            f"{d_name} ({d_unit or '-'})")
        try:
            export_table_to_pdf(path, "HMI PANEL DATA REPORT", info_lines,
                                 headers, widths, table_rows, units=units,
                                 orientation="portrait")
            audit_trail.log("REPORT", report_filter["display"], "Exported Data Report PDF", path)
            show_export_done_dialog("Report", path)
        except Exception as e:
            traceback.print_exc()
            messagebox.showerror("Export PDF", f"Could not export PDF:\n{e}")

    pump_loading()

    # ==================================================================
    # 5) TRENDS SCREEN - full-screen trend charts, opened from the
    #    TRENDS button on the start menu (and the Live Display top bar).
    #    Pick a display and see live line charts of its TEMP/RH/DP over
    #    time (sampled automatically every few seconds, independent of
    #    the Report screen's logging), with its current Low/High
    #    setpoints drawn as dashed reference lines. Screenshot (PNG) and
    #    Export PDF (vector chart + full data table) are both provided.
    # ==================================================================
    trends_top = tk.Frame(trends_screen, bg=COL_TOPBAR_BG, height=MAIN_MENU_HEIGHT,
                           highlightbackground=COL_PANEL_BORDER, highlightthickness=1)
    trends_top.pack(side="top", fill="x")
    trends_top.pack_propagate(False)
    tk.Frame(trends_screen, bg=COL_ACCENT_BLUE, height=ACCENT_LINE_HEIGHT).pack(side="top", fill="x")

    tk.Button(trends_top, text="\u2190 Back", command=lambda: back_from_trends(),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=(10, 4), pady=4)
    tk.Button(trends_top, text="\u2302 Menu", command=lambda: show_screen("menu"),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=4, pady=4)
    tk.Label(trends_top, text="TRENDS", bg=COL_TOPBAR_BG, fg=COL_WHITE,
             font=("Segoe UI", 13, "bold")).pack(side="left", padx=20)

    trends_status_top_label = tk.Label(trends_top, text=f"Sampling every {TREND_SAMPLE_SECONDS}s",
                                        bg=COL_TOPBAR_BG, fg=COL_MUTED, font=("Segoe UI", 10, "bold"))
    trends_status_top_label.pack(side="right", padx=14)

    # ---- Controls row ----
    trends_controls_row = tk.Frame(trends_screen, bg=COL_BG_OUTER)
    trends_controls_row.pack(side="top", fill="x", padx=8, pady=(8, 6))

    tk.Label(trends_controls_row, text="Display:", bg=COL_BG_OUTER, fg=COL_WHITE,
             font=("Segoe UI", 10, "bold")).pack(side="left", padx=(4, 6))
    trend_display_var = tk.StringVar(value="")
    trend_display_combo = ttk.Combobox(trends_controls_row, textvariable=trend_display_var,
                                        values=[], state="readonly", width=24,
                                        font=("Segoe UI", 10))
    trend_display_combo.pack(side="left", padx=(0, 14))
    trend_display_combo.bind("<<ComboboxSelected>>", lambda e: refresh_trends_screen())

    tk.Button(trends_controls_row, text="Refresh", command=lambda: refresh_trends_screen(),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=4, cursor="hand2", bd=0
              ).pack(side="left", padx=(0, 10))

    tk.Button(trends_controls_row, text="\U0001f4f7 Screenshot", command=lambda: take_trends_screenshot(),
              bg="#1f4f7a", fg="#ffffff", activebackground="#28649c",
              activeforeground="#ffffff", font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=4, cursor="hand2", bd=0
              ).pack(side="left", padx=(0, 10))

    tk.Button(trends_controls_row, text="\U0001f4c4 Export PDF", command=lambda: export_trend_pdf(),
              bg="#1f6f3f", fg="#ffffff", activebackground="#26884d",
              activeforeground="#ffffff", font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=4, cursor="hand2", bd=0
              ).pack(side="right", padx=(0, 10))

    # ---- Series visibility checkboxes - TEMP/RH/DP are now drawn all
    # together on ONE combined chart, each in its own colour. These
    # three tick-boxes control PV / High Setpoint / Low Setpoint
    # visibility for ALL THREE parameters at once - untick one and
    # that line disappears from every parameter's plot, not just one. ----
    show_pv_var = tk.BooleanVar(value=True)
    show_high_var = tk.BooleanVar(value=True)
    show_low_var = tk.BooleanVar(value=True)

    def on_series_visibility_changed():
        draw_trend_chart()

    chk_style = dict(bg=COL_BG_OUTER, fg=COL_WHITE, selectcolor=COL_MENUBAR_BG,
                      activebackground=COL_BG_OUTER, activeforeground=COL_WHITE,
                      font=("Segoe UI", 9, "bold"), cursor="hand2",
                      command=on_series_visibility_changed)
    tk.Label(trends_controls_row, text="Show:", bg=COL_BG_OUTER, fg=COL_MUTED,
             font=("Segoe UI", 9, "italic")).pack(side="left", padx=(14, 4))
    tk.Checkbutton(trends_controls_row, text="PV (Live Values)", variable=show_pv_var,
                   **chk_style).pack(side="left", padx=(0, 6))
    tk.Checkbutton(trends_controls_row, text="High Setpoint", variable=show_high_var,
                   **chk_style).pack(side="left", padx=(0, 6))
    tk.Checkbutton(trends_controls_row, text="Low Setpoint", variable=show_low_var,
                   **chk_style).pack(side="left", padx=(0, 6))

    # ---- Chart Y-axis limits row - a LOCAL, display-only override of
    # what range each chart is drawn over (and what the dashed
    # reference lines/PDF use). This does NOT write anything to the
    # Modbus device - it only changes how the chart is scaled/drawn,
    # separate from the device's own Low/High setpoint registers. ----
    trends_limits_row = tk.Frame(trends_screen, bg=COL_BG_OUTER)
    trends_limits_row.pack(side="top", fill="x", padx=8, pady=(0, 6))
    tk.Label(trends_limits_row,
             text="Chart Y-Axis Limits (this display only - display setting, "
                  "does not change the device):",
             bg=COL_BG_OUTER, fg=COL_MUTED, font=("Segoe UI", 9, "italic")
             ).pack(side="left", padx=(4, 10))

    def make_limit_entry(parent, label_text):
        tk.Label(parent, text=label_text, bg=COL_BG_OUTER, fg=COL_WHITE,
                 font=("Segoe UI", 9)).pack(side="left", padx=(4, 2))
        e = tk.Entry(parent, width=6, font=("Segoe UI", 9), bg=COL_MENUBAR_BG, fg=COL_WHITE,
                     insertbackground=COL_WHITE, relief="flat", justify="center")
        e.pack(side="left")
        return e

    temp_min_entry = make_limit_entry(trends_limits_row, "Temp Min:")
    temp_max_entry = make_limit_entry(trends_limits_row, "Max:")
    rh_min_entry = make_limit_entry(trends_limits_row, "   RH Min:")
    rh_max_entry = make_limit_entry(trends_limits_row, "Max:")
    dp_min_entry = make_limit_entry(trends_limits_row, "   DP Min:")
    dp_max_entry = make_limit_entry(trends_limits_row, "Max:")

    tk.Button(trends_limits_row, text="Apply Limits", command=lambda: apply_trend_limits(),
              bg=COL_ACCENT_BLUE, fg="#ffffff", activebackground=COL_ACCENT_BLUE_HOVER,
              activeforeground="#ffffff", font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=3, cursor="hand2", bd=0
              ).pack(side="left", padx=(10, 6))
    tk.Button(trends_limits_row, text="Clear (Auto)", command=lambda: clear_trend_limits(),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=3, cursor="hand2", bd=0
              ).pack(side="left")

    trend_chart_limits = {}   # display name -> {"temp": (min,max)|None, "rh":..., "dp":...}

    # ---- History view row - lets the operator pull older trend data
    # straight out of the database (the live chart above only ever
    # shows the last ~2.7 hours from memory). Same Date/Time format as
    # the Report screen's filter, pre-filled with "now" so it's never
    # blank. The DB query runs on a background thread (never freezes
    # the screen) with a small "Loading..." popup shown only while it's
    # actually working. ----
    trend_view_state = {"mode": "live", "hist_points": None, "hist_display": None, "zoom": None}
    trend_chart_geom = {}   # filled by draw_trend_chart(): t0/span/margin_x/chart_right, used for drag-zoom math

    trend_history_row = tk.Frame(trends_screen, bg=COL_BG_OUTER)
    trend_history_row.pack(side="top", fill="x", padx=8, pady=(0, 6))

    tk.Label(trend_history_row, text="History:", bg=COL_BG_OUTER, fg=COL_WHITE,
             font=("Segoe UI", 10, "bold")).pack(side="left", padx=(4, 6))
    tk.Label(trend_history_row, text="From (DD-MM-YYYY):", bg=COL_BG_OUTER, fg=COL_WHITE,
             font=("Segoe UI", 9)).pack(side="left", padx=(0, 4))
    trend_from_date_entry = tk.Entry(trend_history_row, width=11, font=("Segoe UI", 10),
                                      bg=COL_MENUBAR_BG, fg=COL_WHITE, insertbackground=COL_WHITE,
                                      relief="flat", justify="center")
    trend_from_date_entry.pack(side="left", padx=(0, 4))
    trend_from_time_entry = tk.Entry(trend_history_row, width=6, font=("Segoe UI", 10),
                                      bg=COL_MENUBAR_BG, fg=COL_WHITE, insertbackground=COL_WHITE,
                                      relief="flat", justify="center")
    trend_from_time_entry.pack(side="left", padx=(0, 12))

    tk.Label(trend_history_row, text="To (DD-MM-YYYY):", bg=COL_BG_OUTER, fg=COL_WHITE,
             font=("Segoe UI", 9)).pack(side="left", padx=(0, 4))
    trend_to_date_entry = tk.Entry(trend_history_row, width=11, font=("Segoe UI", 10),
                                    bg=COL_MENUBAR_BG, fg=COL_WHITE, insertbackground=COL_WHITE,
                                    relief="flat", justify="center")
    trend_to_date_entry.pack(side="left", padx=(0, 4))
    trend_to_time_entry = tk.Entry(trend_history_row, width=6, font=("Segoe UI", 10),
                                    bg=COL_MENUBAR_BG, fg=COL_WHITE, insertbackground=COL_WHITE,
                                    relief="flat", justify="center")
    trend_to_time_entry.pack(side="left", padx=(0, 12))

    _tnow = datetime.datetime.now()
    trend_from_date_entry.insert(0, (_tnow - datetime.timedelta(days=2)).strftime("%d-%m-%Y"))
    trend_from_time_entry.insert(0, _tnow.strftime("%H:%M"))
    trend_to_date_entry.insert(0, _tnow.strftime("%d-%m-%Y"))
    trend_to_time_entry.insert(0, _tnow.strftime("%H:%M"))

    tk.Button(trend_history_row, text="Show History", command=lambda: show_trend_history(),
              bg=COL_ACCENT_BLUE, fg="#ffffff", activebackground=COL_ACCENT_BLUE_HOVER,
              activeforeground="#ffffff", font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=3, cursor="hand2", bd=0
              ).pack(side="left", padx=(0, 6))

    trend_live_btn = tk.Button(trend_history_row, text="\u25c0 Back to Live",
                                command=lambda: back_to_trend_live(),
                                bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
                                activeforeground=COL_WHITE, font=("Segoe UI", 9, "bold"),
                                relief="flat", padx=10, pady=3, cursor="hand2", bd=0)

    trend_reset_zoom_btn = tk.Button(trend_history_row, text="\u2716 Reset Zoom",
                                      command=lambda: reset_trend_zoom(),
                                      bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
                                      activeforeground=COL_WHITE, font=("Segoe UI", 9, "bold"),
                                      relief="flat", padx=10, pady=3, cursor="hand2", bd=0)

    trend_mode_label = tk.Label(trend_history_row, text="", bg=COL_BG_OUTER, fg=COL_MUTED,
                                 font=("Segoe UI", 9, "italic"))
    trend_mode_label.pack(side="left", padx=(6, 0))

    def update_trend_mode_controls():
        if trend_view_state["mode"] == "history":
            trend_live_btn.pack(side="left", padx=(0, 6))
        else:
            trend_live_btn.pack_forget()
        if trend_view_state["zoom"] is not None:
            trend_reset_zoom_btn.pack(side="left", padx=(0, 6))
        else:
            trend_reset_zoom_btn.pack_forget()
        if trend_view_state["mode"] == "history":
            z = " (zoomed)" if trend_view_state["zoom"] else ""
            trend_mode_label.config(
                text=f"Showing saved history for {trend_view_state['hist_display']}{z} - "
                     "drag on the chart to zoom in")
        else:
            z = " (zoomed)" if trend_view_state["zoom"] else ""
            trend_mode_label.config(text=f"Live{z} - drag on the chart to zoom in")

    def show_loading_popup(text):
        popup = tk.Toplevel(root)
        popup.title("")
        popup.configure(bg=COL_PANEL_BG)
        popup.overrideredirect(True)
        popup.transient(root)
        w, h = 280, 70
        rx, ry = root.winfo_rootx(), root.winfo_rooty()
        rw, rh = root.winfo_width(), root.winfo_height()
        popup.geometry(f"{w}x{h}+{rx + (rw - w) // 2}+{ry + (rh - h) // 2}")
        tk.Frame(popup, bg=COL_ACCENT_BLUE, height=3).pack(side="top", fill="x")
        tk.Label(popup, text=text, bg=COL_PANEL_BG, fg=COL_WHITE,
                 font=("Segoe UI", 10, "bold")).pack(expand=True, pady=18)
        popup.update_idletasks()
        popup.update()
        return popup

    def show_trend_history():
        name = trend_display_var.get()
        app = trend_apps_by_name().get(name)
        if app is None:
            messagebox.showinfo("Trend History", "Select a display first.")
            return
        fd = parse_ddmmyyyy_hhmm(trend_from_date_entry.get(), trend_from_time_entry.get(), "00:00")
        td = parse_ddmmyyyy_hhmm(trend_to_date_entry.get(), trend_to_time_entry.get(), "23:59")
        if not fd or not td or fd is None or td is None:
            messagebox.showerror("Invalid Date",
                                  "Please enter dates as DD-MM-YYYY (e.g. 15-07-2026) "
                                  "and times as HH:MM (e.g. 09:30).")
            return
        dt_from = datetime.datetime.strptime(fd, "%Y-%m-%d %H:%M")
        dt_to = datetime.datetime.strptime(td, "%Y-%m-%d %H:%M")
        if dt_from >= dt_to:
            messagebox.showerror("Invalid Range", "'From' must be earlier than 'To'.")
            return
        if not db.ok:
            messagebox.showerror("Trend History",
                                  "The local database isn't available this session, "
                                  "so saved history can't be loaded.")
            return

        popup = show_loading_popup("Loading trend history \u2026 please wait")
        result = {}

        def worker():
            result["points"] = db.fetch_trend_range(app.config_suffix, dt_from, dt_to)

        t = threading.Thread(target=worker, daemon=True)
        t.start()

        def poll():
            if t.is_alive():
                root.after(60, poll)
                return
            try:
                popup.destroy()
            except Exception:
                pass
            points = result.get("points") or []
            if not points:
                messagebox.showinfo("Trend History",
                                     "No saved data found for that display in that date/time range.")
                return
            trend_view_state["mode"] = "history"
            trend_view_state["hist_points"] = points
            trend_view_state["hist_display"] = name
            trend_view_state["zoom"] = None
            update_trend_mode_controls()
            draw_trend_chart()

        root.after(60, poll)

    def back_to_trend_live():
        trend_view_state["mode"] = "live"
        trend_view_state["hist_points"] = None
        trend_view_state["hist_display"] = None
        trend_view_state["zoom"] = None
        update_trend_mode_controls()
        draw_trend_chart()

    def reset_trend_zoom():
        trend_view_state["zoom"] = None
        update_trend_mode_controls()
        draw_trend_chart()

    update_trend_mode_controls()

    # ---- Hover tooltip - "touch" any pen (TEMP/RH/DP line) with the
    # mouse and a small box appears showing that point's value, time,
    # and Low/High setpoints; move off the line and it disappears -
    # standard SCADA trend-screen behaviour. trend_hit_points is
    # rebuilt by draw_trend_chart() every redraw with every plotted
    # point's screen position so hovering can find the nearest one. ----
    trend_hit_points = []
    HOVER_SNAP_PX = 7

    def clear_trend_hover():
        trends_canvas.delete("hover_tooltip")

    def on_trend_hover(event):
        clear_trend_hover()
        if not trend_hit_points:
            return
        best = None
        best_d2 = (HOVER_SNAP_PX * 1.6) ** 2
        for px, py, ts, val, label, unit, color, lo, hi in trend_hit_points:
            d2 = (px - event.x) ** 2 + (py - event.y) ** 2
            if d2 < best_d2:
                best_d2 = d2
                best = (px, py, ts, val, label, unit, color, lo, hi)
        if best is None:
            return
        px, py, ts, val, label, unit, color, lo, hi = best

        trends_canvas.create_oval(px - 4, py - 4, px + 4, py + 4, outline=color, width=2,
                                   tags="hover_tooltip")

        lines = [f"{label}: {val:.1f} {unit}", ts.strftime("%Y-%m-%d %H:%M:%S")]
        if lo is not None:
            lines.append(f"Low SP: {lo:.1f}")
        if hi is not None:
            lines.append(f"High SP: {hi:.1f}")
        box_w, line_h = 150, 14
        box_h = line_h * len(lines) + 10
        bx = px + 12
        by = py - box_h - 12
        cw = trends_canvas.winfo_width()
        if bx + box_w > cw:
            bx = px - box_w - 12
        if by < 0:
            by = py + 12
        trends_canvas.create_rectangle(bx, by, bx + box_w, by + box_h,
                                        fill=COL_PANEL_BG, outline=color, width=1,
                                        tags="hover_tooltip")
        for i, ln in enumerate(lines):
            trends_canvas.create_text(bx + 8, by + 8 + i * line_h, anchor="nw", text=ln,
                                       fill=(color if i == 0 else COL_WHITE),
                                       font=("Segoe UI", 8, "bold" if i == 0 else "normal"),
                                       tags="hover_tooltip")

    # ---- Status bar (packed BEFORE the expanding chart area so it
    # reserves its strip at the bottom, same fix as the other screens) ----
    trends_status_bar = tk.Frame(trends_screen, bg=COL_TOPBAR_BG, height=26,
                                  highlightbackground=COL_PANEL_BORDER, highlightthickness=1)
    trends_status_bar.pack(side="bottom", fill="x")
    trends_status_bar_label = tk.Label(trends_status_bar, text="No trend data yet.",
                                        bg=COL_TOPBAR_BG, fg=COL_MUTED, font=("Segoe UI", 9),
                                        anchor="w")
    trends_status_bar_label.pack(side="left", padx=10, pady=3)

    # ---- Chart area ----
    trends_chart_frame = tk.Frame(trends_screen, bg=COL_PANEL_BG,
                                   highlightbackground=COL_PANEL_BORDER, highlightthickness=1)
    trends_chart_frame.pack(side="top", fill="both", expand=True, padx=8, pady=(0, 8))
    trends_canvas = tk.Canvas(trends_chart_frame, bg=COL_PANEL_BG, highlightthickness=0)
    trends_canvas.pack(fill="both", expand=True)

    def trend_apps_by_name():
        return {a.config["labels"].get("title", a.default_title_text): a for a in apps}

    def refresh_trend_display_options():
        names = sorted(trend_apps_by_name().keys())
        current = trend_display_var.get()
        trend_display_combo["values"] = names
        if names and current not in names:
            trend_display_var.set(names[0])

    def draw_trend_chart(event=None):
        trends_canvas.delete("all")
        clear_trend_hover()
        name = trend_display_var.get()
        app = trend_apps_by_name().get(name)
        W = max(200, trends_canvas.winfo_width())
        H = max(150, trends_canvas.winfo_height())
        trend_hit_points.clear()

        if app is None:
            trend_chart_geom.clear()
            trends_canvas.create_text(W / 2, H / 2, text="Select a display above",
                                       fill=COL_MUTED, font=("Segoe UI", 13))
            return

        if (trend_view_state["mode"] == "history"
                and trend_view_state["hist_display"] == name
                and trend_view_state["hist_points"] is not None):
            points = list(trend_view_state["hist_points"])
        else:
            points = list(app.trend_history)
        if trend_view_state["zoom"] is not None:
            z0, z1 = trend_view_state["zoom"]
            points = [p for p in points if z0 <= p[0] <= z1]
        if not points:
            trend_chart_geom.clear()
            trends_canvas.create_text(
                W / 2, H / 2,
                text="No trend data yet for this display -\n"
                     f"it is sampled automatically every {TREND_SAMPLE_SECONDS} seconds.",
                fill=COL_MUTED, font=("Segoe UI", 12), justify="center")
            return

        t0, t1 = points[0][0], points[-1][0]
        span = (t1 - t0).total_seconds() or 1.0
        cfg = app.config
        labels = cfg.get("labels", {})
        chart_limits = trend_chart_limits.get(name, {})
        show_pv = show_pv_var.get()
        show_high = show_high_var.get()
        show_low = show_low_var.get()

        lo_hi = {}
        for p in ("temp", "rh", "dp"):
            live_key, high_key, low_key = PARAM_KEYS[p]
            lo_hi[p] = (app.last_values.get(low_key), app.last_values.get(high_key))

        series_defs = [
            ("temp", 1, labels.get("temp_name", "TEMP"), labels.get("temp_unit", ""),
             PARAM_ACCENT["temp"]),
            ("rh", 2, labels.get("rh_name", "RH"), labels.get("rh_unit", ""),
             PARAM_ACCENT["rh"]),
            ("dp", 3, labels.get("dp_name", "DP"), labels.get("dp_unit", ""),
             PARAM_ACCENT["dp"]),
        ]

        # ---- Several Y-axes side-by-side (one per parameter, like a
        # real multi-pen SCADA trend screen: Axis 1 = TEMP in its own
        # units, Axis 2 = RH, Axis 3 = DP) plus ONE shared chart area
        # where all three pens are overlaid, each mapped through its
        # OWN axis scale. ----
        axis_col_w = 50
        n_axes = len(series_defs)
        axes_left = 10
        margin_x = axes_left + axis_col_w * n_axes + 8
        right_margin = 78     # room for each pen's current-value callout
        top_pad = 26
        bottom_axis_h = 22
        chart_top = top_pad
        chart_bottom = H - bottom_axis_h
        if chart_bottom <= chart_top:
            chart_bottom = chart_top + 40
        chart_right = W - right_margin
        trend_chart_geom.clear()
        trend_chart_geom.update({"t0": t0, "span": span, "margin_x": margin_x,
                                  "chart_right": chart_right})

        trends_canvas.create_rectangle(margin_x, chart_top, chart_right, chart_bottom,
                                        outline=COL_PANEL_BORDER)

        n_ticks = 6
        x_ticks = [(k / n_ticks, t0 + datetime.timedelta(seconds=(k / n_ticks) * span))
                   for k in range(n_ticks + 1)]
        for x_norm, ts in x_ticks:
            px = margin_x + x_norm * (chart_right - margin_x)
            trends_canvas.create_line(px, chart_top, px, chart_bottom,
                                       fill=COL_PANEL_BORDER, dash=(1, 2))
            trends_canvas.create_text(px, chart_bottom + 11, text=ts.strftime("%H:%M:%S"),
                                       fill=COL_MUTED, font=("Segoe UI", 8))
        trends_canvas.create_text((margin_x + chart_right) / 2, chart_bottom + 22,
                                   text="Time", fill=COL_MUTED, font=("Segoe UI", 8, "italic"))

        for axis_i, (key, idx, label, unit, color) in enumerate(series_defs):
            vals = [pt[idx] for pt in points if pt[idx] is not None]
            lo, hi = lo_hi[key]
            all_vals = list(vals)
            if lo is not None:
                all_vals.append(lo)
            if hi is not None:
                all_vals.append(hi)
            if not all_vals:
                vmin, vmax = 0.0, 1.0
            else:
                vmin, vmax = min(all_vals), max(all_vals)
                if vmin == vmax:
                    vmin -= 1
                    vmax += 1
                pad = (vmax - vmin) * 0.12
                vmin -= pad
                vmax += pad

            # Manual Y-axis limit override for this display/parameter,
            # if the operator set one - takes priority over auto-scale.
            override = chart_limits.get(key)
            if override:
                omin, omax = override
                if omin is not None:
                    vmin = omin
                if omax is not None:
                    vmax = omax

            def to_xy(x_norm, val, _top=chart_top, _bot=chart_bottom, _vmin=vmin, _vmax=vmax):
                px = margin_x + x_norm * (chart_right - margin_x)
                py = (_bot - ((val - _vmin) / (_vmax - _vmin)) * (_bot - _top)
                      if _vmax > _vmin else _bot)
                return px, py

            # ---- This parameter's own vertical axis ruler, drawn in
            # its own column to the left of the shared chart area. ----
            axis_x = axes_left + axis_col_w * (axis_i + 1) - 4
            trends_canvas.create_line(axis_x, chart_top, axis_x, chart_bottom, fill=color, width=1)
            scale_note = " *" if override else ""
            trends_canvas.create_text(axis_x, chart_top - 12,
                                       text=f"{label} ({unit}){scale_note}", fill=color,
                                       font=("Segoe UI", 8, "bold"), anchor="s")
            for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
                yv = vmin + frac * (vmax - vmin)
                _, py = to_xy(0, yv)
                trends_canvas.create_line(axis_x - 4, py, axis_x, py, fill=color)
                trends_canvas.create_text(axis_x - 6, py, text=f"{yv:.1f}", fill=color,
                                           font=("Segoe UI", 7), anchor="e")

            if show_low and lo is not None:
                _, py = to_xy(0, lo)
                trends_canvas.create_line(margin_x, py, chart_right, py,
                                           fill=COL_YELLOW, dash=(4, 3))
                trends_canvas.create_text(
                    margin_x + 6, py + 3, anchor="nw",
                    text=f"{label} Low SP: {lo:.1f} {unit}", fill=COL_YELLOW,
                    font=("Segoe UI", 8, "bold"))
            if show_high and hi is not None:
                _, py = to_xy(0, hi)
                trends_canvas.create_line(margin_x, py, chart_right, py,
                                           fill=COL_RED, dash=(4, 3))
                trends_canvas.create_text(
                    margin_x + 6, py - 3, anchor="sw",
                    text=f"{label} High SP: {hi:.1f} {unit}", fill=COL_RED,
                    font=("Segoe UI", 8, "bold"))

            if show_pv:
                segments, cur_seg = [], []
                for pt in points:
                    val = pt[idx]
                    if val is None:
                        if cur_seg:
                            segments.append(cur_seg)
                            cur_seg = []
                        continue
                    x_norm = (pt[0] - t0).total_seconds() / span
                    px, py = to_xy(x_norm, val)
                    cur_seg.append((px, py))
                    # Remember every plotted point for hover hit-testing.
                    trend_hit_points.append((px, py, pt[0], val, label, unit, color, lo, hi))
                if cur_seg:
                    segments.append(cur_seg)
                for seg in segments:
                    if len(seg) >= 2:
                        flat = [c for xy in seg for c in xy]
                        trends_canvas.create_line(*flat, fill=color, width=2)
                    elif len(seg) == 1:
                        x, y = seg[0]
                        trends_canvas.create_oval(x - 2, y - 2, x + 2, y + 2,
                                                   fill=color, outline=color)
                if vals:
                    _, py = to_xy((points[-1][0] - t0).total_seconds() / span, vals[-1])
                    trends_canvas.create_text(chart_right + 4, py, anchor="w",
                                               text=f"{vals[-1]:.1f}", fill=color,
                                               font=("Segoe UI", 9, "bold"))

    # ---- Drag-to-zoom: press and drag left-to-right across the chart
    # to select a time range; releasing zooms the chart into it (works
    # on both the live view and a loaded History view). A short drag
    # (< 10px, i.e. basically a click) is ignored so it doesn't fight
    # with the hover tooltip. Only ever touches the already-plotted
    # points list and redraws the same canvas - no extra data is
    # fetched for a zoom, so it stays instant. ----
    trend_drag_state = {"x0": None}

    def on_trend_press(event):
        geom = trend_chart_geom
        if geom and geom["margin_x"] <= event.x <= geom["chart_right"]:
            trend_drag_state["x0"] = event.x

    def on_trend_drag(event):
        if trend_drag_state["x0"] is None:
            return
        geom = trend_chart_geom
        x0 = trend_drag_state["x0"]
        x1 = max(geom["margin_x"], min(geom["chart_right"], event.x))
        trends_canvas.delete("zoom_drag_box")
        trends_canvas.create_rectangle(min(x0, x1), 0, max(x0, x1), trends_canvas.winfo_height(),
                                        fill=COL_ACCENT_BLUE, outline=COL_ACCENT_BLUE,
                                        stipple="gray25", tags="zoom_drag_box")

    def on_trend_release(event):
        x0 = trend_drag_state["x0"]
        trend_drag_state["x0"] = None
        trends_canvas.delete("zoom_drag_box")
        geom = trend_chart_geom
        if x0 is None or not geom:
            return
        x1 = max(geom["margin_x"], min(geom["chart_right"], event.x))
        if abs(x1 - x0) < 10:
            return
        xa, xb = sorted((x0, x1))
        span_px = geom["chart_right"] - geom["margin_x"]
        if span_px <= 0:
            return
        norm_a = (xa - geom["margin_x"]) / span_px
        norm_b = (xb - geom["margin_x"]) / span_px
        t0, span = geom["t0"], geom["span"]
        trend_view_state["zoom"] = (t0 + datetime.timedelta(seconds=norm_a * span),
                                     t0 + datetime.timedelta(seconds=norm_b * span))
        update_trend_mode_controls()
        draw_trend_chart()

    trends_canvas.bind("<Configure>", draw_trend_chart)
    trends_canvas.bind("<Motion>", lambda e: on_trend_hover(e))
    trends_canvas.bind("<Leave>", lambda e: clear_trend_hover())
    trends_canvas.bind("<ButtonPress-1>", on_trend_press)
    trends_canvas.bind("<B1-Motion>", on_trend_drag)
    trends_canvas.bind("<ButtonRelease-1>", on_trend_release)

    def load_trend_limit_entries():
        name = trend_display_var.get()
        lim = trend_chart_limits.get(name, {})
        for key, (e_min, e_max) in (("temp", (temp_min_entry, temp_max_entry)),
                                     ("rh", (rh_min_entry, rh_max_entry)),
                                     ("dp", (dp_min_entry, dp_max_entry))):
            e_min.delete(0, "end")
            e_max.delete(0, "end")
            pair = lim.get(key)
            if pair:
                mn, mx = pair
                if mn is not None:
                    e_min.insert(0, f"{mn:g}")
                if mx is not None:
                    e_max.insert(0, f"{mx:g}")

    def apply_trend_limits():
        name = trend_display_var.get()
        if not name:
            messagebox.showinfo("Chart Limits", "Select a display first.")
            return

        def parse_pair(e_min, e_max):
            s_min, s_max = e_min.get().strip(), e_max.get().strip()
            if not s_min and not s_max:
                return None
            try:
                return (float(s_min) if s_min else None, float(s_max) if s_max else None)
            except ValueError:
                return "error"

        new_limits = {}
        for key, (e_min, e_max) in (("temp", (temp_min_entry, temp_max_entry)),
                                     ("rh", (rh_min_entry, rh_max_entry)),
                                     ("dp", (dp_min_entry, dp_max_entry))):
            pair = parse_pair(e_min, e_max)
            if pair == "error":
                messagebox.showerror("Chart Limits", f"'{key.upper()}' Min/Max must be numbers "
                                                       "(or left blank for auto).")
                return
            if pair is not None:
                new_limits[key] = pair
        if new_limits:
            trend_chart_limits[name] = new_limits
        else:
            trend_chart_limits.pop(name, None)
        draw_trend_chart()

    def clear_trend_limits():
        name = trend_display_var.get()
        trend_chart_limits.pop(name, None)
        for e in (temp_min_entry, temp_max_entry, rh_min_entry, rh_max_entry,
                  dp_min_entry, dp_max_entry):
            e.delete(0, "end")
        draw_trend_chart()



    def refresh_trends_screen():
        if trend_view_state["mode"] == "history" and trend_view_state["hist_display"] != trend_display_var.get():
            trend_view_state["mode"] = "live"
            trend_view_state["hist_points"] = None
            trend_view_state["hist_display"] = None
            trend_view_state["zoom"] = None
            update_trend_mode_controls()
        refresh_trend_display_options()
        load_trend_limit_entries()
        draw_trend_chart()
        name = trend_display_var.get()
        app = trend_apps_by_name().get(name)
        if app is not None:
            n = len(app.trend_history)
            conn = "Connected" if app.connected else "Disconnected"
            rng = ""
            if app.trend_history:
                rt0 = app.trend_history[0][0]
                rt1 = app.trend_history[-1][0]
                rng = (f"   |   Range: {rt0.strftime('%Y-%m-%d %H:%M:%S')} to "
                       f"{rt1.strftime('%Y-%m-%d %H:%M:%S')}")
            trends_status_bar_label.config(
                text=f"Display: {name}   |   Status: {conn}   |   Samples: {n}{rng}")
        else:
            trends_status_bar_label.config(text="No displays available yet.")

    def take_trends_screenshot():
        try:
            from PIL import ImageGrab
        except ImportError:
            messagebox.showerror("Screenshot", "Screenshot needs the Pillow library, which "
                                                 "isn't installed.\n\nInstall it with:\n"
                                                 "pip install pillow")
            return
        root.update_idletasks()
        x = trends_screen.winfo_rootx()
        y = trends_screen.winfo_rooty()
        w = trends_screen.winfo_width()
        h = trends_screen.winfo_height()
        default_name = f"HMI_Trend_Screenshot_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        path = filedialog.asksaveasfilename(defaultextension=".png", initialfile=default_name,
                                             filetypes=[("PNG image", "*.png")])
        if not path:
            return
        try:
            img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
            img.save(path)
            messagebox.showinfo("Screenshot", f"Screenshot saved:\n{path}")
        except Exception as e:
            traceback.print_exc()
            messagebox.showerror("Screenshot", f"Could not capture screenshot:\n{e}")

    def export_trend_pdf():
        name = trend_display_var.get()
        app = trend_apps_by_name().get(name)
        if app is None:
            messagebox.showinfo("Export PDF", "Select a display first.")
            return
        points = list(app.trend_history)
        if not points:
            messagebox.showinfo("Export PDF", "No trend data collected yet for this display - "
                                                "wait a few seconds and try again.")
            return
        lo_hi = {}
        for p in ("temp", "rh", "dp"):
            live_key, high_key, low_key = PARAM_KEYS[p]
            lo_hi[p] = (app.last_values.get(low_key), app.last_values.get(high_key))
        labels = app.config.get("labels", {})
        param_labels = {
            "temp": (labels.get("temp_name", "TEMPERATURE") or "TEMPERATURE",
                     labels.get("temp_unit", "")),
            "rh": (labels.get("rh_name", "HUMIDITY") or "HUMIDITY", labels.get("rh_unit", "")),
            "dp": (labels.get("dp_name", "DEW POINT") or "DEW POINT", labels.get("dp_unit", "")),
        }
        default_name = (f"HMI_Trend_{name.replace(' ', '_')}_"
                         f"{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf")
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile=default_name,
                                             filetypes=[("PDF files", "*.pdf")])
        if not path:
            return
        try:
            export_trend_chart_pdf(path, name, points, setpoints=lo_hi,
                                    y_limits=trend_chart_limits.get(name, {}),
                                    param_labels=param_labels, orientation="landscape",
                                    show_pv=show_pv_var.get(), show_high=show_high_var.get(),
                                    show_low=show_low_var.get())
            audit_trail.log("REPORT", name, "Exported Trend Report PDF", path)
            show_export_done_dialog("Trend Report", path)
        except Exception as e:
            traceback.print_exc()
            messagebox.showerror("Export PDF", f"Could not export PDF:\n{e}")

    def trend_sample_tick():
        try:
            now = datetime.datetime.now()
            for app in apps:
                if app.connected:
                    temp_v = app.last_values.get("temp_live")
                    rh_v = app.last_values.get("rh_live")
                    dp_v = app.last_values.get("dp_live")
                    app.trend_history.append((now, temp_v, rh_v, dp_v))
                    db.insert_trend_sample(app.config_suffix, now, temp_v, rh_v, dp_v)
                else:
                    # Disconnected - record an explicit gap so the trend
                    # line actually STOPS here instead of drawing a
                    # straight line across the outage once it
                    # reconnects and fresh data resumes.
                    app.trend_history.append((now, None, None, None))
            if screen_state["current"] == "trends":
                draw_trend_chart()
        except Exception:
            traceback.print_exc()
        root.after(TREND_SAMPLE_SECONDS * 1000, trend_sample_tick)

    pump_loading()

    # ==================================================================
    # 6) AUDIT TRAIL SCREEN - full-screen, permanent operator action
    #    log: connections, setpoint writes, alarm acknowledgements, and
    #    report exports, each with date/time - opened from the AUDIT
    #    TRAIL tile on the start menu (and the Live Display top bar).
    # ==================================================================
    audit_top = tk.Frame(audit_screen, bg=COL_TOPBAR_BG, height=MAIN_MENU_HEIGHT,
                          highlightbackground=COL_PANEL_BORDER, highlightthickness=1)
    audit_top.pack(side="top", fill="x")
    audit_top.pack_propagate(False)
    tk.Frame(audit_screen, bg=COL_ACCENT_BLUE, height=ACCENT_LINE_HEIGHT).pack(side="top", fill="x")

    tk.Button(audit_top, text="\u2190 Back", command=lambda: back_from_audit(),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=(10, 4), pady=4)
    tk.Button(audit_top, text="\u2302 Menu", command=lambda: show_screen("menu"),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="left", padx=4, pady=4)
    tk.Label(audit_top, text="AUDIT TRAIL", bg=COL_TOPBAR_BG, fg=COL_WHITE,
             font=("Segoe UI", 13, "bold")).pack(side="left", padx=20)

    def export_audit_pdf():
        entries = audit_trail.get_snapshot(2000)
        if not entries:
            messagebox.showinfo("Export PDF", "The Audit Trail is empty - nothing to export yet.")
            return
        default_name = f"HMI_AuditTrail_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile=default_name,
                                             filetypes=[("PDF files", "*.pdf")])
        if not path:
            return
        headers = ["SL", "Date", "Time", "Category", "Display", "Action", "Details"]
        units = [""] * len(headers)
        widths = [26, 58, 46, 62, 90, 130, 210]
        table_rows = []
        for sl, e in enumerate(reversed(entries), start=1):
            table_rows.append([sl, e["date"], e["time"], e["category"], e["display"],
                                e["action"], e["details"]])
        info_lines = [f"Total entries: {len(entries)}"]
        try:
            export_table_to_pdf(path, "HMI PANEL AUDIT TRAIL", info_lines,
                                 headers, widths, table_rows, units=units,
                                 orientation="landscape")
            audit_trail.log("REPORT", "ALL", "Exported Audit Trail PDF", path)
            show_export_done_dialog("Audit Trail", path)
        except Exception as e:
            traceback.print_exc()
            messagebox.showerror("Export PDF", f"Could not export PDF:\n{e}")

    tk.Button(audit_top, text="\U0001f4c4 Export PDF", command=lambda: export_audit_pdf(),
              bg="#1f6f3f", fg="#ffffff", activebackground="#26884d",
              activeforeground="#ffffff", font=("Segoe UI", 10, "bold"),
              relief="flat", padx=12, pady=5, cursor="hand2", bd=0
              ).pack(side="right", padx=(4, 10), pady=4)

    audit_count_label = tk.Label(audit_top, text="Total entries: 0",
                                  bg=COL_TOPBAR_BG, fg=COL_WHITE, font=("Segoe UI", 10, "bold"))
    audit_count_label.pack(side="right", padx=14)

    # ---- Filter row ----
    audit_filter_row = tk.Frame(audit_screen, bg=COL_BG_OUTER)
    audit_filter_row.pack(side="top", fill="x", padx=8, pady=(8, 6))
    tk.Label(audit_filter_row, text="Category:", bg=COL_BG_OUTER, fg=COL_WHITE,
             font=("Segoe UI", 10, "bold")).pack(side="left", padx=(4, 6))
    audit_category_var = tk.StringVar(value="All")
    audit_category_combo = ttk.Combobox(
        audit_filter_row, textvariable=audit_category_var,
        values=["All", "SYSTEM", "CONNECTION", "SETPOINT", "ALARM", "REPORT"],
        state="readonly", width=14, font=("Segoe UI", 10))
    audit_category_combo.pack(side="left", padx=(0, 14))
    audit_category_combo.bind("<<ComboboxSelected>>", lambda e: refresh_audit_screen())

    tk.Button(audit_filter_row, text="Refresh", command=lambda: refresh_audit_screen(),
              bg=COL_MENUBAR_BG, fg=COL_WHITE, activebackground="#3d434c",
              activeforeground=COL_WHITE, font=("Segoe UI", 9, "bold"),
              relief="flat", padx=10, pady=4, cursor="hand2", bd=0
              ).pack(side="left", padx=(0, 10))

    # ---- Table ----
    audit_body = tk.Frame(audit_screen, bg=COL_BG_OUTER)
    audit_body.pack(side="top", fill="both", expand=True, padx=8, pady=(0, 8))

    audit_cols = ("slno", "date", "time", "category", "display", "action", "details")
    audit_holder, audit_tree = make_scrollable_tree(audit_body, audit_cols, height=22,
                                                      selectmode="browse")
    for col, txt, w in [("slno", "SL No", 55), ("date", "Date", 90), ("time", "Time", 80),
                         ("category", "Category", 100), ("display", "Display", 150),
                         ("action", "Action", 180), ("details", "Details", 340)]:
        audit_tree.heading(col, text=txt)
        audit_tree.column(col, width=w, anchor="center" if col in ("slno", "date", "time",
                                                                    "category") else "w")
    audit_holder.pack(side="top", fill="both", expand=True)

    audit_tree.tag_configure("cat_system", foreground=COL_MUTED)
    audit_tree.tag_configure("cat_connection", foreground=COL_ACCENT_BLUE)
    audit_tree.tag_configure("cat_setpoint", foreground=COL_YELLOW)
    audit_tree.tag_configure("cat_alarm", foreground=COL_ALARM_BRIGHT_RED)
    audit_tree.tag_configure("cat_report", foreground=COL_ALARM_NORMAL_TEXT)

    def refresh_audit_screen():
        entries = audit_trail.get_snapshot(2000)
        cat = audit_category_var.get()
        if cat and cat != "All":
            entries = [e for e in entries if e["category"] == cat]
        audit_tree.delete(*audit_tree.get_children())
        tag_map = {"SYSTEM": "cat_system", "CONNECTION": "cat_connection",
                   "SETPOINT": "cat_setpoint", "ALARM": "cat_alarm", "REPORT": "cat_report"}
        for sl, e in enumerate(reversed(entries), start=1):
            audit_tree.insert("", "end",
                               values=(sl, e["date"], e["time"], e["category"], e["display"],
                                       e["action"], e["details"]),
                               tags=(tag_map.get(e["category"], ""),))
        audit_count_label.config(text=f"Total entries: {audit_trail.count()}    "
                                       f"(showing {len(entries)})")

    # ------------------------------------------------------------------
    # Show the centre START MENU first (fast, few widgets) and only then
    # kick off building the 12 heavy display panels and the periodic
    # background tickers - this is what makes the window itself appear
    # essentially instantly, with the displays coming up moments later
    # in the background instead of blocking the window from opening.
    # ------------------------------------------------------------------
    show_screen("menu")
    hide_loading()
    root.after(10, load_history_from_db)
    root.after(50, build_next_panel)
    root.after(50, refresh_panel_geom_cache)
    root.after(600, alarm_screen_tick)
    root.after(700, alarm_badge_tick)
    root.after(2000, trend_sample_tick)
    root.after(200, tick_live_clock)
    root.after(200, tick_menu_status)

    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("=" * 70)
        print("HMI Panel failed to start. Full error below:")
        print("=" * 70)
        traceback.print_exc()
        try:
            input("\nPress Enter to close...")
        except Exception:
            pass
