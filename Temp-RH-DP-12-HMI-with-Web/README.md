# Modbus 12-Display Monitor

### Version 2.3 – Real Communication Edition

## Overview

Modbus 12-Display Monitor is a Python-based desktop application designed to monitor live Modbus register values using 12 independent display panels.

The application supports real Modbus TCP, RTU and ASCII communication. It features a modern dark-themed interface with automatic polling, connection monitoring and a read-only web dashboard.

## Features

- 12 independent Modbus display panels.
- Real Modbus TCP, RTU and ASCII communication.
- Supports Function Codes 01, 02, 03 and 04.
- Write Single Register (Function Code 06).
- Decimal, Hex, Binary, Signed and Float32 data formats.
- Configurable Slave ID, IP address, port and COM port.
- Adjustable baud rate, parity, data bits and stop bits.
- Automatic register polling.
- Automatic connection recovery and reconnection.
- Live connection status indicators.
- Multiple display layouts (4×3, 3×4, 6×2 and 2×6).
- Auto-hiding configuration menus.
- Save and load display configurations.
- CSV data export.
- Admin password protection.
- Screen lock with view-only mode.
- Read-only Web Dashboard for mobile phones and browsers.
- Automatic settings backup and restore.

## Requirements

- Windows 10 / Windows 11
- Python 3.14
- pymodbus
- pyserial

## Installation

Install the required Python packages:

```bash
pip install pymodbus pyserial
```

## How to Run

1. Save the Python code as `main.py`.
2. Open Command Prompt in the project folder.
3. Install the required packages.
4. Run the application:

```bash
python main.py
```

5. The application will open in full-screen mode with 12 display panels.

## Modbus Configuration

Each display can be configured independently.

Available settings:

| Setting | Description |
|---|---|
| Protocol | TCP / RTU / ASCII |
| Host/IP | Modbus device IP address |
| Port | TCP communication port |
| COM Port | Serial communication port |
| Slave ID | Modbus device ID |
| Function Code | FC01 / FC02 / FC03 / FC04 |
| Start Address | Starting register address |
| Register Count | Number of registers |
| Data Format | Decimal / Hex / Binary / Signed / Float32 |
| Poll Interval | Data refresh time |
| Timeout | Communication timeout |

## Web Dashboard

The application includes a built-in read-only HTTP web server.

- Start the Web View from the main menu.
- Select an available HTTP port (default: 8080).
- Open the displayed IP address from a phone or computer browser.
- Devices must be connected to the same local network.
- Live register values and connection status update automatically.

Example:

```text
http://192.168.1.100:8080
```

The web dashboard is read-only and does not provide register write or configuration controls.

## Admin Protection

The application includes password-based administration.

- Set an administrator password.
- Change the existing password.
- Lock the application screen.
- Hide configuration menus while locked.
- Unlock using `Ctrl + Alt + U`.

## Keyboard Shortcuts

| Shortcut | Function |
|---|---|
| ESC | Toggle Fullscreen |
| F11 | Toggle Fullscreen |
| Ctrl + Alt + U | Unlock Screen |

## Configuration Storage

Application settings are automatically saved in:

```text
%USERPROFILE%\ModbusHMI\hmi_settings.json
```

Saved settings include display configurations, communication parameters, screen layout and administrator password hash.

## Author

Modbus 12-Display Monitor Project

**Technology:** Python 3.14, Tkinter, Pymodbus
