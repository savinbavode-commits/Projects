"""
ModSim Pro X
------------
A single-file Modbus TCP slave simulator, inspired by WinTECH's ModSim.

Python 3.14
pymodbus 3.6.9
PySide6 >= 6.11

Run:
    python modsim_pro_x.py

WHAT CHANGED IN THIS VERSION
-----------------------------
1. No more auto-pushed demo data.
   Registers now start completely blank (0 / unchecked) when the server
   starts. Nothing is written to any address until you type a value or
   flip a bit yourself, or a real Modbus master writes to it. (Use
   Setup -> Load Demo Data if you want the old sample pattern back.)

2. ModScan / Modicon addressing, correctly starting at 1:
       Coils              (0x)  ->  00001 - 09999
       Discrete Inputs    (1x)  ->  10001 - 19999
       Input Registers    (3x)  ->  30001 - 39999
       Holding Registers  (4x)  ->  40001 - 49999
   The first row of every table is address 1 of that table (00001,
   10001, 30001, or 40001) - this was already correct, the "1" you were
   seeing before was really the auto-loaded demo data, not an
   addressing bug.

3. New column layout:
       Address | Value | Hex | Bit 15 | Bit 14 | ... | Bit 0
   "Value" sits right after "Address" and is the one plain text field
   you type a decimal value into. "Hex" is a read-only mirror of Value.
   Each "Bit N" column is an individual, clickable checkbox - click one
   and that single bit flips, and Value/Hex update immediately to
   match. This mirrors ModScan/ModSim's bit-level register view.
   Coils / Discrete Inputs only need Address + Value, since each point
   there IS a single bit - Value itself is a checkbox for those tables.

4. A real, working menu bar (File / Connection / Setup / Display /
   Window / Help) with functioning submenus, replacing the old empty
   placeholder menus.
   NOTE: WinTECH doesn't publish an exact menu/label reference for
   ModSim, so this reproduces the standard functionality every Modbus
   slave simulator needs (connect/disconnect, point-type selection,
   register load/save, display options) organized the way ModSim
   organizes it. If you have the real ModSim in front of you and want
   exact wording/order matched, tell me the labels and I'll line them
   up exactly.
"""

import sys
import os
import json
import math
import wave
import struct
import socket
import tempfile
import traceback
from datetime import datetime
from threading import Lock, Thread

from PySide6.QtCore import Qt, QAbstractTableModel, QTimer, QUrl, QSize
from PySide6.QtGui import QActionGroup, QColor
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QFormLayout,
    QVBoxLayout,
    QHBoxLayout,
    QComboBox,
    QLineEdit,
    QLabel,
    QPushButton,
    QSplitter,
    QToolBar,
    QTableView,
    QHeaderView,
    QAbstractItemView,
    QListWidget,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QMessageBox,
    QSizePolicy,
)

try:
    from PySide6.QtMultimedia import QSoundEffect
    HAS_QSOUND = True
except ImportError:  # pragma: no cover - QtMultimedia not installed
    HAS_QSOUND = False

from pymodbus.datastore import ModbusSlaveContext, ModbusServerContext

try:
    from pymodbus.datastore import BaseModbusDataBlock
except ImportError:  # pragma: no cover - fallback for older/newer layouts
    from pymodbus.datastore.store import BaseModbusDataBlock

from pymodbus.server import StartTcpServer

try:
    from pymodbus.server import ServerStop
except ImportError:  # pragma: no cover - older/newer pymodbus layouts
    ServerStop = None


# =====================================================================
# Network helpers
# =====================================================================

def get_local_ip_addresses():
    """Return all IPv4 addresses available on this PC."""

    ips = ["127.0.0.1"]

    try:
        hostname = socket.gethostname()

        for result in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = result[4][0]

            if ip not in ips:
                ips.append(ip)

    except Exception:
        pass

    return sorted(ips)


# =====================================================================
# Theme
# =====================================================================

def load_dark_theme():

    return """
    QMainWindow{
        background:#1b1f24;
    }

    QWidget{
        background:#1b1f24;
        color:white;
        font-size:10pt;
    }

    QMenuBar{
        background:#2b2f34;
    }

    QMenuBar::item:selected{
        background:#3b82f6;
    }

    QMenu{
        background:#2b2f34;
    }

    QMenu::item:selected{
        background:#3b82f6;
    }

    QToolBar{
        background:#2b2f34;
    }

    QHeaderView::section{
        background:#2b2f34;
        color:white;
        padding:4px;
        border:1px solid #1b1f24;
    }

    QTableView{
        gridline-color:#3b4048;
        selection-background-color:#3b82f6;
    }

    QPushButton{
        background:#2b2f34;
        border:1px solid #3b4048;
        padding:6px;
        border-radius:4px;
    }

    QPushButton:hover{
        background:#3b82f6;
    }

    QLineEdit, QComboBox{
        background:#2b2f34;
        border:1px solid #3b4048;
        padding:4px;
        border-radius:3px;
    }
    """


# =====================================================================
# Notification tone generator (used for distinct Connect / Disconnect
# sounds - see MainWindow._setup_sounds())
# =====================================================================

def _generate_tone_wav(path, frequency, duration_ms=150, volume=0.5, sample_rate=44100):
    """
    Writes a short single-frequency tone to a WAV file. Used instead of
    bundling audio assets, so the connect/disconnect sounds can differ
    in pitch with zero extra files to ship alongside this script.
    """

    n_samples = int(sample_rate * duration_ms / 1000)
    fade_samples = max(1, int(sample_rate * 0.01))  # 10ms fade in/out, avoids clicks

    with wave.open(path, "w") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)

        frames = bytearray()

        for i in range(n_samples):
            t = i / sample_rate
            envelope = min(1.0, i / fade_samples, (n_samples - i) / fade_samples)
            sample = volume * envelope * math.sin(2 * math.pi * frequency * t)
            frames += struct.pack("<h", int(sample * 32767))

        wav_file.writeframes(bytes(frames))


# =====================================================================
# Register Manager - central, thread-safe memory for all four Modbus
# data tables. This is the SINGLE source of truth for both the live
# Modbus server and the UI table. Registers start blank (0 / False) -
# nothing is auto-populated.
# =====================================================================

class RegisterManager:

    def __init__(self):

        self.lock = Lock()

        # 65536 Registers / bits per table - all blank until the user
        # (or a connected Modbus master) writes to them.
        self.holding = [0] * 65536
        self.input = [0] * 65536
        self.coils = [False] * 65536
        self.discrete = [False] * 65536

        # Communication statistics ("# of Polls" / "# of Responses"),
        # incremented by ManagerDataBlock whenever a Modbus master reads
        # or writes any table. Shown at the top of the window.
        self.stats_lock = Lock()
        self.polls = 0
        self.responses = 0

    # -----------------------------------
    # Communication statistics
    # -----------------------------------

    def record_poll(self):
        with self.stats_lock:
            self.polls += 1

    def record_response(self):
        with self.stats_lock:
            self.responses += 1

    def get_stats(self):
        with self.stats_lock:
            return self.polls, self.responses

    def reset_stats(self):
        with self.stats_lock:
            self.polls = 0
            self.responses = 0

    # -----------------------------------
    # Holding Registers
    # -----------------------------------

    def get_holding(self, address):
        with self.lock:
            return self.holding[address]

    def set_holding(self, address, value):
        with self.lock:
            self.holding[address] = int(value) & 0xFFFF

    def get_holding_block(self, start, count):
        with self.lock:
            return self.holding[start:start + count]

    def set_holding_block(self, start, values):
        with self.lock:
            for i, value in enumerate(values):
                self.holding[start + i] = int(value) & 0xFFFF

    # -----------------------------------
    # Input Registers
    # -----------------------------------

    def get_input(self, address):
        with self.lock:
            return self.input[address]

    def set_input(self, address, value):
        with self.lock:
            self.input[address] = int(value) & 0xFFFF

    def get_input_block(self, start, count):
        with self.lock:
            return self.input[start:start + count]

    # -----------------------------------
    # Coils
    # -----------------------------------

    def get_coil(self, address):
        with self.lock:
            return self.coils[address]

    def set_coil(self, address, value):
        with self.lock:
            self.coils[address] = bool(value)

    def get_coil_block(self, start, count):
        with self.lock:
            return self.coils[start:start + count]

    # -----------------------------------
    # Discrete Inputs
    # -----------------------------------

    def get_discrete(self, address):
        with self.lock:
            return self.discrete[address]

    def set_discrete(self, address, value):
        with self.lock:
            self.discrete[address] = bool(value)

    def get_discrete_block(self, start, count):
        with self.lock:
            return self.discrete[start:start + count]

    # -----------------------------------
    # Reset
    # -----------------------------------

    def clear_all(self):
        with self.lock:
            self.holding = [0] * 65536
            self.input = [0] * 65536
            self.coils = [False] * 65536
            self.discrete = [False] * 65536

    # -----------------------------------
    # Demo Data (manual only - see Setup -> Load Demo Data)
    # -----------------------------------

    def load_demo_data(self):
        with self.lock:
            for i in range(1000):
                # Start the sample pattern at 1 (register 0 / address
                # 40001 shows 1, not 0), matching what you'd expect from
                # a "first value" in a demo data set.
                n = i + 1
                self.holding[i] = n
                self.input[i] = n * 10
                self.coils[i] = (n % 2 == 1)
                self.discrete[i] = (n % 3 == 0)

    # -----------------------------------
    # Save / Load a full snapshot to/from disk
    # -----------------------------------

    def to_dict(self):
        with self.lock:
            return {
                "holding": list(self.holding),
                "input": list(self.input),
                "coils": list(self.coils),
                "discrete": list(self.discrete),
            }

    def load_dict(self, data):
        with self.lock:
            for key in ("holding", "input", "coils", "discrete"):
                if key not in data:
                    continue

                arr = getattr(self, key)
                values = data[key]

                for i, value in enumerate(values):
                    if i >= len(arr):
                        break

                    if key in ("coils", "discrete"):
                        arr[i] = bool(value)
                    else:
                        arr[i] = int(value) & 0xFFFF


# =====================================================================
# Modbus Datastore - the bridge between RegisterManager and pymodbus.
# =====================================================================

class ManagerDataBlock(BaseModbusDataBlock):
    """
    A Modbus data block backed directly by one array on a RegisterManager.

    reg_type must be one of: "holding", "input", "coils", "discrete"

    Because this reads/writes the RegisterManager arrays in place (no
    copies), the UI table and the live Modbus context are always
    perfectly in sync.
    """

    def __init__(self, manager: RegisterManager, reg_type: str):
        super().__init__()
        self.manager = manager
        self.reg_type = reg_type
        self.address = 0

    def _array(self):
        return getattr(self.manager, self.reg_type)

    def validate(self, address, count=1):
        arr = self._array()
        return 0 <= address and (address + count) <= len(arr)

    def getValues(self, address, count=1):
        self.manager.record_poll()

        with self.manager.lock:
            arr = self._array()
            result = list(arr[address:address + count])

        self.manager.record_response()
        return result

    def setValues(self, address, values):
        self.manager.record_poll()

        with self.manager.lock:
            arr = self._array()
            is_bit = self.reg_type in ("coils", "discrete")

            for i, value in enumerate(values):
                if is_bit:
                    arr[address + i] = bool(value)
                else:
                    arr[address + i] = int(value) & 0xFFFF

        self.manager.record_response()


class RegisterDataStore:
    """
    Creates the Modbus datastore from the RegisterManager. Registers
    start blank - nothing is auto-loaded here.
    """

    def __init__(self):

        self.manager = RegisterManager()

        self.store = ModbusSlaveContext(
            di=ManagerDataBlock(self.manager, "discrete"),
            co=ManagerDataBlock(self.manager, "coils"),
            hr=ManagerDataBlock(self.manager, "holding"),
            ir=ManagerDataBlock(self.manager, "input"),
            zero_mode=True,
        )

        self.context = ModbusServerContext(
            slaves=self.store,
            single=True,
        )

    def get_context(self):
        return self.context

    def get_manager(self):
        return self.manager


# =====================================================================
# Modbus TCP Server
# =====================================================================

class ModbusServer:

    def __init__(self):

        self.ip = "127.0.0.1"
        self.port = 5020

        self.running = False

        self.datastore = RegisterDataStore()

    # -----------------------------

    def set_ip(self, ip):
        self.ip = ip

    def set_port(self, port):
        self.port = int(port)

    # -----------------------------

    def get_context(self):
        return self.datastore.get_context()

    def get_manager(self):
        return self.datastore.get_manager()

    # -----------------------------

    def start(self):

        if self.running:
            return

        self.running = True

        print("=" * 50)
        print(" ModSim Pro X ")
        print("=" * 50)
        print(f"Server IP   : {self.ip}")
        print(f"Server Port : {self.port}")
        print()

        try:
            StartTcpServer(
                context=self.get_context(),
                address=(self.ip, self.port),
            )
        finally:
            # StartTcpServer() returns once ServerStop() is called (or on
            # error) - make sure our flag reflects that.
            self.running = False

    # -----------------------------

    def stop(self):

        if not self.running:
            return

        # StartTcpServer() blocks forever by itself - just flipping a flag
        # never actually shuts it down. ServerStop() signals the running
        # synchronous server to shut down.
        if ServerStop is not None:
            try:
                ServerStop()
            except Exception as exc:
                print(f"Warning: ServerStop() failed: {exc}")

        self.running = False


class ServerThread(Thread):

    def __init__(self, server_callback):
        super().__init__(daemon=True)

        self.server_callback = server_callback
        self._running = False
        self.error = None

    @property
    def running(self):
        return self._running

    def run(self):
        self._running = True
        self.error = None

        try:
            self.server_callback()

        except Exception as e:
            self.error = e
            traceback.print_exc()

        finally:
            self._running = False

    def stop(self):
        """
        Actual server shutdown is handled inside ModbusServer.stop()
        by calling ServerStop(). Here we only update thread status.
        """
        self._running = False


# =====================================================================
# Register Table Model (Qt) - ModScan / Modicon style addressing,
# with per-bit checkbox editing.
# =====================================================================

ADDRESS_BASE = {
    "coils": 1,          # 00001 - 09999
    "discrete": 10001,   # 10001 - 19999
    "input": 30001,      # 30001 - 39999
    "holding": 40001,    # 40001 - 49999
}

TYPE_LABELS = {
    "coils": "Coils (0x)",
    "discrete": "Discrete Inputs (1x)",
    "input": "Input Registers (3x)",
    "holding": "Holding Registers (4x)",
}

BIT_COUNT = 16

COL_ADDRESS = 0
COL_VALUE = 1        # ALWAYS unsigned Integer - never changes with Display Format
COL_FORMAT = 2        # header/content follows the Display Format selector
COL_BITS_START = 3    # only present for word-type (holding / input) tables

FORMAT_HEADERS = {
    "integer": "Integer",
    "decimal": "Decimal",
    "hex": "Hex",
}


def _checkstate_is_checked(value):
    """Normalizes a Qt.CheckState (enum or int) coming from setData()."""
    try:
        return int(value) == int(Qt.Checked)
    except Exception:
        return bool(value)


class RegisterModel(QAbstractTableModel):
    """
    Displays live register data in ModScan / Modicon style addressing:

        Coils              (0x)  ->  00001 - 09999
        Discrete Inputs    (1x)  ->  10001 - 19999
        Input Registers    (3x)  ->  30001 - 39999
        Holding Registers  (4x)  ->  40001 - 49999

    Columns:
        Word-type tables (Holding / Input):
            Address | Value | <Format> | Bit 15 | Bit 14 | ... | Bit 0

            "Value" always shows the unsigned Integer (0..65535) and
            never changes - it's a stable reference column regardless
            of what's picked in Display Format.

            "<Format>" sits right next to it. Its header text AND
            content follow the Display Format selector:
                Integer -> header "Integer", unsigned 0..65535
                Decimal -> header "Decimal", signed -32768..32767
                Hex     -> header "Hex",     4 hex digits (no "0x")
            Editing either Value or <Format> writes the same register,
            so they always agree.

            Selecting "Binary" hides <Format> and shows the 16
            individual bit checkboxes instead - Value still never
            hides.

        Bit-type tables (Coils / Discrete Inputs):
            Address | Value
            "Value" itself is a checkbox, since each point is one bit.

    Reads/writes go straight to the RegisterManager - the same object
    the live Modbus server datastore uses - so what you see here is
    always the real, current value, and edits are instantly visible to
    a connected Modbus master.
    """

    VALUE_BG = QColor("#fdf6b2")     # light highlight so Value reads as editable
    VALUE_FG = QColor("#111111")

    def __init__(self, manager, reg_type="holding", size=9999):
        super().__init__()

        self.manager = manager
        self.reg_type = reg_type
        self.size = size

        # Controls the <Format> column's header text AND how it reads/
        # writes: "integer" (unsigned), "decimal" (signed), or "hex".
        # This never affects the Value column, which always shows
        # unsigned Integer.
        self.format_mode = "integer"

        # Which underlying array index row 0 maps to (0-based). Row N
        # always reads/writes arr[start_address + N]. The UI's "Start
        # Address" field is 1-based (Modbus-style: 1 = first register),
        # so MainWindow converts before calling set_start_address().
        self.start_address = 0

    # -----------------------------------
    # Type switching (Holding / Input / Coils / Discrete)
    # -----------------------------------

    def set_type(self, reg_type):

        if reg_type not in ADDRESS_BASE:
            return

        self.beginResetModel()
        self.reg_type = reg_type
        self.endResetModel()

    def set_format_mode(self, mode):

        if mode not in FORMAT_HEADERS:
            return

        self.format_mode = mode

        # Header text changed (Integer/Decimal/Hex) - tell the view.
        self.headerDataChanged.emit(Qt.Horizontal, COL_FORMAT, COL_FORMAT)
        self.refresh()

    def set_start_address(self, start_address_zero_based):
        """start_address_zero_based is the 0-based array index row 0
        should map to. Callers working with the 1-based UI field should
        pass (value - 1)."""

        arr_len = len(getattr(self.manager, self.reg_type))
        max_start = max(0, arr_len - self.size)

        self.start_address = max(0, min(int(start_address_zero_based), max_start))
        self.refresh()

    def is_bit_type(self):
        return self.reg_type in ("coils", "discrete")

    def _headers(self):

        if self.is_bit_type():
            return ["Address", "Value"]

        headers = ["Address", "Value", FORMAT_HEADERS[self.format_mode]]
        headers += [f"Bit {15 - i}" for i in range(BIT_COUNT)]
        return headers

    # -----------------------------------
    # QAbstractTableModel interface
    # -----------------------------------

    def rowCount(self, parent=None):
        return self.size

    def columnCount(self, parent=None):
        return len(self._headers())

    def headerData(self, section, orientation, role):

        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            headers = self._headers()
            if 0 <= section < len(headers):
                return headers[section]

        return None

    def flags(self, index):

        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        col = index.column()

        if self.is_bit_type():
            if col == COL_VALUE:
                base |= Qt.ItemIsUserCheckable
        else:
            if col in (COL_VALUE, COL_FORMAT):
                base |= Qt.ItemIsEditable
            elif col >= COL_BITS_START:
                base |= Qt.ItemIsUserCheckable

        return base

    def data(self, index, role=Qt.DisplayRole):

        if not index.isValid():
            return None

        row = index.row()
        col = index.column()

        # ---- Address column ----
        if col == COL_ADDRESS:
            if role == Qt.DisplayRole:
                return f"{ADDRESS_BASE[self.reg_type] + self.start_address + row:05d}"
            return None

        arr = getattr(self.manager, self.reg_type)
        arr_index = self.start_address + row

        with self.manager.lock:
            raw = arr[arr_index]

        # ---- Bit-type tables: Coils / Discrete Inputs ----
        if self.is_bit_type():
            if col == COL_VALUE:
                if role == Qt.CheckStateRole:
                    return Qt.Checked if raw else Qt.Unchecked
                if role == Qt.BackgroundRole:
                    return self.VALUE_BG
            return None

        # ---- Word-type tables: Holding / Input Registers ----
        int_value = int(raw)

        if col == COL_VALUE:
            # Stable Integer column - always unsigned, regardless of
            # Display Format.
            if role == Qt.BackgroundRole:
                return self.VALUE_BG

            if role == Qt.ForegroundRole:
                return self.VALUE_FG

            if role in (Qt.DisplayRole, Qt.EditRole):
                return int_value

            return None

        if col == COL_FORMAT:

            if role == Qt.BackgroundRole:
                return self.VALUE_BG

            if role == Qt.ForegroundRole:
                return self.VALUE_FG

            if role in (Qt.DisplayRole, Qt.EditRole):

                if self.format_mode == "hex":
                    return format(int_value, "04X")

                if self.format_mode == "decimal" and int_value >= 32768:
                    return int_value - 65536

                return int_value

            return None

        if col >= COL_BITS_START:
            if role == Qt.CheckStateRole:
                bit_index = 15 - (col - COL_BITS_START)
                return Qt.Checked if (int_value >> bit_index) & 1 else Qt.Unchecked
            return None

        return None

    def setData(self, index, value, role=Qt.EditRole):

        row = index.row()
        col = index.column()

        arr = getattr(self.manager, self.reg_type)
        arr_index = self.start_address + row

        # ---- Bit-type tables: Value column is a checkbox ----
        if self.is_bit_type():

            if col != COL_VALUE or role != Qt.CheckStateRole:
                return False

            new_value = _checkstate_is_checked(value)

            with self.manager.lock:
                arr[arr_index] = new_value

            self._emit_row_changed(row)
            return True

        # ---- Word-type tables: Value column (always Integer) ----

        if col == COL_VALUE and role == Qt.EditRole:

            try:
                new_value = int(value) & 0xFFFF
            except (TypeError, ValueError):
                return False

            with self.manager.lock:
                arr[arr_index] = new_value

            self._emit_row_changed(row)
            return True

        # ---- Word-type tables: <Format> column ----

        if col == COL_FORMAT and role == Qt.EditRole:

            try:
                if self.format_mode == "hex":
                    text = str(value).strip()

                    if text.lower().startswith("0x"):
                        text = text[2:]

                    new_value = int(text, 16) & 0xFFFF
                else:
                    # int(value) & 0xFFFF correctly wraps negative
                    # (signed decimal) input into the same two's-
                    # complement 16-bit storage used for unsigned mode.
                    new_value = int(value) & 0xFFFF

            except (TypeError, ValueError):
                return False

            with self.manager.lock:
                arr[arr_index] = new_value

            self._emit_row_changed(row)
            return True

        if col >= COL_BITS_START and role == Qt.CheckStateRole:

            bit_index = 15 - (col - COL_BITS_START)
            checked = _checkstate_is_checked(value)

            with self.manager.lock:
                current = arr[arr_index]

                if checked:
                    new_value = current | (1 << bit_index)
                else:
                    new_value = current & ~(1 << bit_index) & 0xFFFF

                arr[arr_index] = new_value

            self._emit_row_changed(row)
            return True

        return False

    def _emit_row_changed(self, row):
        """A single edit can change Value, <Format>, AND every bit
        checkbox (e.g. typing a new decimal value flips several bits
        at once) - so just refresh the whole row."""

        self.dataChanged.emit(
            self.index(row, 0),
            self.index(row, self.columnCount() - 1),
        )

    # -----------------------------------
    # Live refresh (values may change from a connected Modbus master)
    # -----------------------------------

    def refresh(self):
        """Full-table refresh - only used for one-off events (Load Demo
        Data, Open file, Clear All, format changes), never on a timer.
        Refreshing all 9999 rows on every tick is what made the UI
        crawl and also kept interrupting in-progress edits."""

        top_left = self.index(0, 0)
        bottom_right = self.index(self.rowCount() - 1, self.columnCount() - 1)

        self.dataChanged.emit(top_left, bottom_right)

    def refresh_rows(self, start_row, end_row):
        """Refresh only a bounded row range - used by the live-poll
        timer so it only touches what's actually on screen."""

        start_row = max(0, start_row)
        end_row = min(self.rowCount() - 1, end_row)

        if start_row > end_row:
            return

        top_left = self.index(start_row, 0)
        bottom_right = self.index(end_row, self.columnCount() - 1)

        self.dataChanged.emit(top_left, bottom_right)


class RegisterTable(QTableView):

    ADDRESS_WIDTH = 90
    VALUE_WIDTH = 90
    FORMAT_WIDTH = 90
    BIT_WIDTH = 46
    ROW_HEIGHT = 24

    def __init__(self, manager, reg_type="holding"):

        super().__init__()

        self.model = RegisterModel(manager, reg_type=reg_type, size=9999)
        self.setModel(self.model)

        # Fixed-width columns instead of ResizeToContents: measuring
        # "best fit" for up to 9999 rows on every redraw is the single
        # biggest cause of the whole UI feeling slow. Fixed widths are
        # essentially free to lay out.
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.horizontalHeader().setStretchLastSection(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.verticalHeader().setDefaultSectionSize(self.ROW_HEIGHT)
        self.setAlternatingRowColors(True)

        # show_bits: turned on by picking "Binary" in the Display
        # Format selector - hides <Format> and shows the bit checkboxes.
        # bit_columns_visible_pref: an independent manual override
        # (Display menu -> Show Bit Columns) so you can peek at bits
        # while in Integer/Decimal/Hex too. Value is ALWAYS shown.
        self.show_bits = False
        self.bit_columns_visible_pref = False

        self._configure_column_widths()
        self._apply_visibility()

        # Poll periodically so values written by a connected Modbus
        # master (a PLC, SCADA system, or ModScan acting as master)
        # show up live in the table. Only the currently visible rows
        # are refreshed, and never while a cell is being edited - both
        # of those were what made typing into "Value" feel broken.
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(500)
        self.refresh_timer.timeout.connect(self._on_refresh_tick)
        self.refresh_timer.start()

    # -----------------------------------
    # Live-poll tick
    # -----------------------------------

    def _on_refresh_tick(self):

        if self.state() == QAbstractItemView.State.EditingState:
            # Don't overwrite the editor the user is currently typing in.
            return

        top_row = self.rowAt(0)
        bottom_row = self.rowAt(max(0, self.viewport().height() - 1))

        if top_row == -1:
            top_row = 0

        if bottom_row == -1:
            bottom_row = min(self.model.rowCount() - 1, top_row + 60)

        self.model.refresh_rows(top_row, bottom_row)

    # -----------------------------------
    # Column sizing
    # -----------------------------------

    def _configure_column_widths(self):

        self.setColumnWidth(COL_ADDRESS, self.ADDRESS_WIDTH)
        self.setColumnWidth(COL_VALUE, self.VALUE_WIDTH)

        if self.model.is_bit_type():
            return

        self.setColumnWidth(COL_FORMAT, self.FORMAT_WIDTH)

        for col in range(COL_BITS_START, self.model.columnCount()):
            self.setColumnWidth(col, self.BIT_WIDTH)

    # -----------------------------------
    # Type / format / start-address switching
    # -----------------------------------

    def set_type(self, reg_type):
        self.model.set_type(reg_type)
        self._configure_column_widths()
        self._apply_visibility()

    def set_start_address(self, start_address_zero_based):
        self.model.set_start_address(start_address_zero_based)

    def set_display_format(self, mode):
        """mode is one of: 'integer', 'decimal', 'hex', 'binary'.

        Integer / Decimal / Hex change the <Format> column's header
        and content. Binary hides <Format> and shows the 16 bit
        checkboxes instead. The Value column never changes and never
        hides - it's always the stable unsigned Integer."""

        if mode not in ("integer", "decimal", "hex", "binary"):
            return

        if mode == "binary":
            self.show_bits = True
        else:
            self.model.set_format_mode(mode)
            self.show_bits = False

        self._apply_visibility()

    def set_bit_columns_visible(self, visible):
        self.bit_columns_visible_pref = visible
        self._apply_visibility()

    def _apply_visibility(self):

        # Value is never hidden - it's the stable Integer reference.
        self.setColumnHidden(COL_VALUE, False)

        if self.model.is_bit_type():
            return

        bits_visible = self.show_bits or self.bit_columns_visible_pref

        # <Format> hides only when Binary was explicitly selected -
        # a manual "Show Bit Columns" peek in Integer/Decimal/Hex mode
        # keeps <Format> visible alongside the bits.
        self.setColumnHidden(COL_FORMAT, self.show_bits)

        for col in range(COL_BITS_START, self.model.columnCount()):
            self.setColumnHidden(col, not bits_visible)


# =====================================================================
# Connection Setup dialog (Connection -> Connection Setup...)
# =====================================================================

class ConnectionSetupDialog(QDialog):

    def __init__(self, parent, ip_choices, ip, port, slave_id):
        super().__init__(parent)

        self.setWindowTitle("Connection Setup")

        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)

        self.ip_box = QComboBox()
        self.ip_box.setEditable(True)
        self.ip_box.addItems(ip_choices)
        self.ip_box.setCurrentText(ip)

        self.port_edit = QLineEdit(str(port))
        self.slave_edit = QLineEdit(str(slave_id))

        form.addRow("Bind Address", self.ip_box)
        form.addRow("Port", self.port_edit)
        form.addRow("Slave ID", self.slave_edit)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout.addWidget(buttons)

    def values(self):
        return (
            self.ip_box.currentText(),
            self.port_edit.text(),
            self.slave_edit.text(),
        )


# =====================================================================
# Main Window
# =====================================================================

# Maps the Function dropdown text to the RegisterManager array name /
# ModScan addressing family used by RegisterModel.
FUNCTION_TO_TYPE = {
    "Holding Registers": "holding",
    "Input Registers": "input",
    "Coils": "coils",
    "Discrete Inputs": "discrete",
}

TYPE_TO_FUNCTION = {v: k for k, v in FUNCTION_TO_TYPE.items()}

POINT_TYPE_MENU_ITEMS = [
    ("01: Coil", "coils"),
    ("02: Discrete Input", "discrete"),
    ("03: Holding Register", "holding"),
    ("04: Input Register", "input"),
]

DISPLAY_FORMAT_ITEMS = ["Integer", "Decimal", "Hex", "Binary"]


class MainWindow(QMainWindow):

    def __init__(self):
        super().__init__()

        self.setWindowTitle("ModSim Pro X")
        self.resize(1400, 800)

        self.current_file = None

        # Server Objects
        self.server = ModbusServer()
        self.server_thread = None

        self._setup_sounds()

        self.create_menu()
        self.create_toolbar()
        self.create_status()
        self.create_layout()

        self.load_ip_addresses()

    # =================================================================
    # Menu Bar
    # =================================================================

    def create_menu(self):

        menu = self.menuBar()

        # ---------------- File ----------------
        file_menu = menu.addMenu("File")

        file_menu.addAction("New", self.action_new)
        file_menu.addAction("Open...", self.action_open)
        file_menu.addAction("Save", self.action_save)
        file_menu.addAction("Save As...", self.action_save_as)
        file_menu.addSeparator()
        file_menu.addAction("Exit", self.close)

        # ---------------- Connection ----------------
        conn_menu = menu.addMenu("Connection")

        conn_menu.addAction("Connect", self.start_server)
        conn_menu.addAction("Disconnect", self.stop_server)
        conn_menu.addSeparator()
        conn_menu.addAction("Connection Setup...", self.action_connection_setup)

        # ---------------- Setup ----------------
        setup_menu = menu.addMenu("Setup")

        point_menu = setup_menu.addMenu("Modbus Point Type")

        self.point_type_group = QActionGroup(self)
        self.point_type_group.setExclusive(True)
        self.point_type_actions = {}

        for label, reg_type in POINT_TYPE_MENU_ITEMS:

            action = point_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(reg_type == "holding")
            action.triggered.connect(
                lambda checked, rt=reg_type: self.set_point_type(rt)
            )

            self.point_type_group.addAction(action)
            self.point_type_actions[reg_type] = action

        setup_menu.addSeparator()
        setup_menu.addAction("Clear All Registers", self.action_clear_registers)
        setup_menu.addAction("Load Demo Data", self.action_load_demo)

        # ---------------- Display ----------------
        display_menu = menu.addMenu("Display")

        format_menu = display_menu.addMenu("Display Format")

        self.format_action_group = QActionGroup(self)
        self.format_action_group.setExclusive(True)
        self.format_actions = {}

        for label in DISPLAY_FORMAT_ITEMS:

            action = format_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(label == "Integer")
            action.triggered.connect(
                lambda checked, l=label: self.set_display_format_from_menu(l)
            )

            self.format_action_group.addAction(action)
            self.format_actions[label.lower()] = action

        display_menu.addSeparator()

        self.action_show_bits = display_menu.addAction("Show Bit Columns")
        self.action_show_bits.setCheckable(True)
        self.action_show_bits.setChecked(True)
        self.action_show_bits.triggered.connect(self.toggle_bit_columns)

        # ---------------- Window ----------------
        window_menu = menu.addMenu("Window")

        self.action_always_top = window_menu.addAction("Always on Top")
        self.action_always_top.setCheckable(True)
        self.action_always_top.triggered.connect(self.toggle_always_on_top)

        # ---------------- Help ----------------
        help_menu = menu.addMenu("Help")
        help_menu.addAction("About ModSim Pro X", self.action_about)

    def create_toolbar(self):

        toolbar = QToolBar()

        self.addToolBar(toolbar)

        start_action = toolbar.addAction("▶ Start")
        start_action.triggered.connect(self.start_server)

        stop_action = toolbar.addAction("■ Stop")
        stop_action.triggered.connect(self.stop_server)

        toolbar.addSeparator()
        toolbar.addAction("Save", self.action_save)
        toolbar.addAction("Open", self.action_open)

        toolbar.addSeparator()

        # "# of Polls" / "# of Responses" - classic Modbus test-tool
        # stats, shown at the top of the window. Incremented every time
        # a connected master reads or writes any table.
        self.stats_label = QLabel("Polls: 0    Responses: 0")
        self.stats_label.setStyleSheet("padding:0 12px; font-size:10pt;")
        toolbar.addWidget(self.stats_label)

        self.stats_timer = QTimer(self)
        self.stats_timer.setInterval(500)
        self.stats_timer.timeout.connect(self._update_stats_label)
        self.stats_timer.start()

        # Push the connection indicator to the far right of the toolbar.
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        toolbar.addWidget(spacer)

        self.connection_label = QLabel()
        self.connection_label.setStyleSheet(
            "font-weight:bold; padding:0 12px; font-size:11pt;"
        )
        toolbar.addWidget(self.connection_label)

        # Blink timer for the green "connected" dot - a static dot barely
        # reads as "live", a slow blink does.
        self._blink_on = True
        self.blink_timer = QTimer(self)
        self.blink_timer.setInterval(600)
        self.blink_timer.timeout.connect(self._toggle_blink)

        self._set_connection_indicator(False)

    def _update_stats_label(self):
        polls, responses = self.server.get_manager().get_stats()
        self.stats_label.setText(f"Polls: {polls}    Responses: {responses}")

    def _toggle_blink(self):

        self._blink_on = not self._blink_on
        color = "#22c55e" if self._blink_on else "#14532d"

        self.connection_label.setStyleSheet(
            f"color:{color}; font-weight:bold; padding:0 12px; font-size:11pt;"
        )

    def _set_connection_indicator(self, connected, ip=None, port=None):

        if connected:
            self.connection_label.setText(f"●  CONNECTED   {ip}:{port}")
            self.blink_timer.start()
        else:
            self.blink_timer.stop()
            self.connection_label.setStyleSheet(
                "color:#ef4444; font-weight:bold; padding:0 12px; font-size:11pt;"
            )
            self.connection_label.setText("●  DISCONNECTED")

    def create_status(self):
        self.statusBar().showMessage("Ready")

    # =================================================================
    # Layout
    # =================================================================

    def create_layout(self):

        splitter = QSplitter()

        self.setCentralWidget(splitter)

        # ---------------- LEFT PANEL ----------------

        left = QWidget()

        form = QFormLayout(left)

        self.ip = QComboBox()

        self.port = QLineEdit("5020")

        self.slave = QLineEdit("1")

        self.start_address = QLineEdit("1")
        self.start_address.editingFinished.connect(self.on_start_address_changed)

        self.function = QComboBox()

        self.function.addItems([
            "Holding Registers",
            "Input Registers",
            "Coils",
            "Discrete Inputs",
        ])

        self.function.currentTextChanged.connect(self.on_function_changed)

        form.addRow("IP Address", self.ip)
        form.addRow("Port", self.port)
        form.addRow("Slave ID", self.slave)
        form.addRow("Start Address", self.start_address)
        form.addRow("Function", self.function)

        # Display Format: controls the Value column's header/content
        # (Integer/Decimal/Hex) for word-type tables. Binary just adds
        # the 16 bit tick-boxes alongside Value - Value never hides.
        self.display_format = QComboBox()
        self.display_format.addItems(DISPLAY_FORMAT_ITEMS)
        self.display_format.currentTextChanged.connect(self.on_display_format_changed)

        form.addRow("Display Format", self.display_format)

        self.start_button = QPushButton("Start Server")
        self.start_button.clicked.connect(self.start_server)

        self.stop_button = QPushButton("Stop Server")
        self.stop_button.clicked.connect(self.stop_server)

        form.addRow(self.start_button)
        form.addRow(self.stop_button)

        # Event log - white "screen" under Stop, each line timestamped
        # with date and time, the same way ModSim logs connection
        # events.
        event_log_label = QLabel("Event Log")

        self.event_log = QListWidget()
        self.event_log.setStyleSheet(
            "background-color:#ffffff; color:#000000;"
            "font-family:Consolas, monospace; font-size:9pt;"
        )
        self.event_log.setMinimumHeight(160)

        form.addRow(event_log_label)
        form.addRow(self.event_log)

        self.log_event("Application started")

        # ---------------- RIGHT PANEL ----------------

        # The table reads/writes the SAME RegisterManager instance the
        # live Modbus server context uses, so it always shows real,
        # current values (and edits here are visible to a connected
        # master immediately).
        initial_type = FUNCTION_TO_TYPE[self.function.currentText()]
        self.table = RegisterTable(self.server.get_manager(), reg_type=initial_type)

        splitter.addWidget(left)
        splitter.addWidget(self.table)

        splitter.setSizes([300, 1000])

    # =================================================================
    # Function dropdown <-> Setup > Modbus Point Type menu (kept in sync)
    # =================================================================

    def on_function_changed(self, text):

        reg_type = FUNCTION_TO_TYPE.get(text, "holding")
        self.table.set_type(reg_type)

        # Coils / Discrete Inputs are already single bits - Integer /
        # Decimal / Binary display format doesn't apply to them.
        is_word_type = reg_type in ("holding", "input")
        self.display_format.setEnabled(is_word_type)

        action = self.point_type_actions.get(reg_type)
        if action is not None:
            action.setChecked(True)

    def on_display_format_changed(self, text):

        self.table.set_display_format(text.lower())

        action = self.format_actions.get(text.lower())
        if action is not None:
            action.setChecked(True)

    def set_display_format_from_menu(self, label):
        # Setting the combo box triggers on_display_format_changed(),
        # which switches the table and re-checks the matching menu item.
        self.display_format.setCurrentText(label)

    def on_start_address_changed(self):

        try:
            value = int(self.start_address.text())
        except ValueError:
            value = 1

        # Start Address is 1-based, like Modbus addressing itself:
        # Start Address 1 -> first register -> address 40001.
        value = max(1, value)
        self.start_address.setText(str(value))

        self.table.set_start_address(value - 1)

    def set_point_type(self, reg_type):
        # Setting the combo box triggers on_function_changed(), which
        # switches the table and re-checks the matching menu action.
        self.function.setCurrentText(TYPE_TO_FUNCTION[reg_type])

    # =================================================================
    # File menu actions
    # =================================================================

    def action_new(self):

        answer = QMessageBox.question(
            self,
            "New",
            "Clear all registers back to 0 / unchecked?",
        )

        if answer != QMessageBox.Yes:
            return

        self.server.get_manager().clear_all()
        self.table.model.refresh()
        self.current_file = None
        self.statusBar().showMessage("All registers cleared")
        self.log_event("New - all registers cleared")

    def action_open(self):

        path, _ = QFileDialog.getOpenFileName(
            self, "Open Register File", "", "ModSim Data (*.json)"
        )

        if not path:
            return

        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)

            self.server.get_manager().load_dict(data)
            self.table.model.refresh()
            self.current_file = path

            self.statusBar().showMessage(f"Loaded {path}")
            self.log_event(f"Opened {path}")

        except Exception as exc:
            QMessageBox.critical(self, "Open Failed", str(exc))

    def action_save(self):

        if not self.current_file:
            self.action_save_as()
            return

        self._save_to(self.current_file)

    def action_save_as(self):

        path, _ = QFileDialog.getSaveFileName(
            self, "Save Register File", "", "ModSim Data (*.json)"
        )

        if not path:
            return

        self._save_to(path)

    def _save_to(self, path):

        try:
            data = self.server.get_manager().to_dict()

            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)

            self.current_file = path
            self.statusBar().showMessage(f"Saved {path}")
            self.log_event(f"Saved {path}")

        except Exception as exc:
            QMessageBox.critical(self, "Save Failed", str(exc))

    # =================================================================
    # Connection menu actions
    # =================================================================

    def action_connection_setup(self):

        dialog = ConnectionSetupDialog(
            self,
            ip_choices=[self.ip.itemText(i) for i in range(self.ip.count())],
            ip=self.ip.currentText(),
            port=self.port.text(),
            slave_id=self.slave.text(),
        )

        if dialog.exec() == QDialog.Accepted:
            ip, port, slave_id = dialog.values()

            if self.ip.findText(ip) == -1:
                self.ip.addItem(ip)

            self.ip.setCurrentText(ip)
            self.port.setText(port)
            self.slave.setText(slave_id)

    # =================================================================
    # Setup menu actions
    # =================================================================

    def action_clear_registers(self):
        self.server.get_manager().clear_all()
        self.table.model.refresh()
        self.statusBar().showMessage("All registers cleared")
        self.log_event("Setup - all registers cleared")

    def action_load_demo(self):
        self.server.get_manager().load_demo_data()
        self.table.model.refresh()
        self.statusBar().showMessage("Demo data loaded")
        self.log_event("Setup - demo data loaded")

    # =================================================================
    # Display menu actions
    # =================================================================

    def toggle_bit_columns(self, checked):
        self.table.set_bit_columns_visible(checked)

    # =================================================================
    # Window menu actions
    # =================================================================

    def toggle_always_on_top(self, checked):

        flags = self.windowFlags()

        if checked:
            flags |= Qt.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowStaysOnTopHint

        self.setWindowFlags(flags)
        self.show()

    # =================================================================
    # Help menu actions
    # =================================================================

    def action_about(self):
        QMessageBox.about(
            self,
            "About ModSim Pro X",
            "ModSim Pro X\n\n"
            "A Modbus TCP slave simulator inspired by WinTECH's ModSim.\n"
            "Built with Python and PySide6 / pymodbus.",
        )

    # =================================================================
    # Server control
    # =================================================================

    def load_ip_addresses(self):

        self.ip.clear()

        try:
            ips = get_local_ip_addresses()

            for ip in ips:
                self.ip.addItem(ip)

        except Exception:
            self.ip.addItem("127.0.0.1")

    def start_server(self):

        if self.server_thread and self.server_thread.running:
            self.statusBar().showMessage("Server already running")
            return

        ip = self.ip.currentText()
        port = int(self.port.text())

        self.server.set_ip(ip)
        self.server.set_port(port)
        self.server.get_manager().reset_stats()

        self.server_thread = ServerThread(self.server.start)
        self.server_thread.start()

        self.statusBar().showMessage(f"Server Running : {ip}:{port}")
        self._set_connection_indicator(True, ip, port)
        self.play_notification_sound(connected=True)
        self.log_event(f"Connected - listening on {ip}:{port}")

    def stop_server(self):

        if self.server_thread:
            self.server.stop()
            self.server_thread.stop()

            self.statusBar().showMessage("Server Stopped")
            self._set_connection_indicator(False)
            self.play_notification_sound(connected=False)
            self.log_event("Disconnected - server stopped")

    def log_event(self, message):
        """Appends a timestamped line to the white Event Log panel."""

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.event_log.addItem(f"{timestamp}   {message}")
        self.event_log.scrollToBottom()

    def _setup_sounds(self):
        """
        Generates two short tone WAV files in memory/temp-disk - a
        higher-pitched "connect" tone and a lower-pitched "disconnect"
        tone - so Start and Stop no longer sound identical. Falls back
        to a plain system beep (same for both) if QtMultimedia isn't
        available in this PySide6 install.
        """

        self._connect_sound = None
        self._disconnect_sound = None

        if not HAS_QSOUND:
            return

        try:
            tmp_dir = tempfile.mkdtemp(prefix="modsim_pro_x_")

            connect_path = os.path.join(tmp_dir, "connect.wav")
            disconnect_path = os.path.join(tmp_dir, "disconnect.wav")

            _generate_tone_wav(connect_path, frequency=880, duration_ms=160)
            _generate_tone_wav(disconnect_path, frequency=392, duration_ms=220)

            self._connect_sound = QSoundEffect(self)
            self._connect_sound.setSource(QUrl.fromLocalFile(connect_path))
            self._connect_sound.setVolume(0.6)

            self._disconnect_sound = QSoundEffect(self)
            self._disconnect_sound.setSource(QUrl.fromLocalFile(disconnect_path))
            self._disconnect_sound.setVolume(0.6)

        except Exception as exc:
            print(f"Warning: could not set up notification sounds: {exc}")
            self._connect_sound = None
            self._disconnect_sound = None

    def play_notification_sound(self, connected):
        """
        Plays the higher-pitched tone on connect and the lower-pitched
        tone on disconnect, so the two are distinguishable by ear - the
        same way ModSim gives you an audible cue on connection state
        changes.
        """

        sound = self._connect_sound if connected else self._disconnect_sound

        if sound is not None:
            sound.play()
        else:
            QApplication.beep()


# =====================================================================
# Entry point
# =====================================================================

def main():
    app = QApplication(sys.argv)

    app.setStyleSheet(load_dark_theme())

    window = MainWindow()
    window.showMaximized()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
