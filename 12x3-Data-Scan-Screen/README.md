# Modbus 12-Display Monitor

## Overview
Modbus 12-Display Monitor is a Python-based desktop application used to monitor live Modbus register values through 12 independent display panels.

It supports Modbus TCP, RTU and ASCII communication with a simple light-theme interface.

## Features
- 12 independent Modbus display panels.
- TCP, RTU and ASCII communication.
- Supports Function Codes 01, 02, 03 and 04.
- Write Single Register (Function Code 06).
- Decimal, Hex, Binary, Signed and Float32 formats.
- Adjustable Slave ID, IP address, COM port and register address.
- Automatic polling and reconnection.
- Multiple screen layouts.
- CSV data export.
- Save and load configuration.
- Admin password and screen-lock option.
- Full-screen monitoring interface.

## Requirements
- Windows 10 / Windows 11
- Python 3.14
- pymodbus
- pyserial

## Installation

Open Command Prompt and run:

```bash
pip install pymodbus pyserial
```

## How to Run

1. Save the Python code as `main.py`.
2. Open Command Prompt in the project folder.
3. Run the following command:

```bash
python main.py
```

4. The 12-display monitoring window will open.
5. Move the mouse over a display to access its configuration and connection menu.
6. Configure the Modbus communication settings and click **Connect** or **Start**.

## Communication Settings

Each display can be configured independently with:

- Protocol: TCP / RTU / ASCII
- IP Address and Port
- COM Port and Baudrate
- Slave ID
- Function Code
- Start Address
- Register Count
- Polling Interval
- Data Format

## Configuration Storage

Application settings are automatically saved in:

`%USERPROFILE%\ModbusHMI\hmi_settings.json`

## Author
Modbus 12-Display Monitor Project
