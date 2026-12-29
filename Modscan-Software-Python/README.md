# Modbus 12-Display Monitor

**Version:** 2.3  
**Platform:** Windows 10 / Windows 11  
**Language:** Python 3.14  
**GUI:** Tkinter

## 1. Project Overview

Modbus 12-Display Monitor is a Windows desktop application developed using Python. It is designed to monitor multiple Modbus devices simultaneously through TCP, RTU and ASCII communication.

The application provides 12 independent display panels with live register values, communication status, configurable polling intervals and data-format options.

It uses a modern industrial dark-theme interface suitable for BMS, EMS, PLC and SCADA monitoring applications.

## 2. Main Features

### 12 Independent Display Panels
- 12 independent Modbus monitoring displays.
- Individual configuration for each display.
- Live register value updates.
- Independent communication settings.
- Automatic reconnection support.

### Communication Protocols
- Modbus TCP
- Modbus RTU
- Modbus ASCII

### Supported Function Codes

| Function Code | Description |
|---|---|
| FC01 | Read Coils |
| FC02 | Read Discrete Inputs |
| FC03 | Read Holding Registers |
| FC04 | Read Input Registers |
| FC06 | Write Single Register |

### Display Data Formats
- Decimal
- Hexadecimal
- Binary
- Signed Integer
- Float32 Big Endian
- Float32 Little Endian

### Connection Configuration

Each display supports configuration of:

- IP Address
- TCP Port
- COM Port
- Slave ID
- Baud Rate
- Data Bits
- Parity
- Stop Bits
- Timeout
- Function Code
- Starting Address
- Register Count
- Polling Interval
- Display Name

### Layout Options

The application supports multiple display layouts:

- 4 × 3
- 3 × 4
- 6 × 2
- 2 × 6

### Additional Features

- Modern dark industrial interface.
- Auto-hide display menu bars.
- Start All / Stop All communication.
- Connect All / Disconnect All.
- Batch configuration.
- Sequential Slave ID configuration.
- CSV data export.
- Save and Load application settings.
- Admin password protection.
- Screen lock and unlock functionality.

## 3. Web Dashboard

The application includes a built-in HTTP web dashboard.

Features:
- View live monitoring data through a web browser.
- Access the dashboard from another device on the same network.
- View data using the application's HTTP API.
- Read-only web access.

Example:

`http://192.168.1.100:8080`

Replace the IP address with the computer's actual network IP address.

API endpoint:

`http://192.168.1.100:8080/api/data`

**Note:** The web dashboard provides read-only monitoring. Register writing and configuration changes are not available through the web interface.

## 4. Software Requirements

- Windows 10 or Windows 11
- Python 3.14
- Tkinter
- pymodbus
- pyserial

## 5. Installation

### Step 1: Install Python

Install Python 3.14 and make sure Python is available through the Windows command prompt.

### Step 2: Install Required Libraries

Open Command Prompt in the project directory and execute:

```bash
pip install pymodbus pyserial
```

### Step 3: Run the Application

Execute:

```bash
python main.py
```

## 6. Application Settings

Application settings are automatically stored in:

```text
%USERPROFILE%\ModbusHMI\hmi_settings.json
```

The saved configuration can be loaded again when restarting the application.

## 7. Admin Protection

The application includes password-based admin protection.

Admin features include:
- Set Admin Password.
- Change Admin Password.
- Lock Application.
- Unlock Application.

The password is stored as a SHA256 hash.

## 8. Keyboard Shortcuts

| Shortcut | Function |
|---|---|
| ESC | Toggle Fullscreen |
| F11 | Toggle Fullscreen |
| Ctrl + Alt + U | Unlock Application |

## 9. Technologies Used

- Python 3.14
- Tkinter
- pymodbus
- pyserial
- HTTP Server
- JSON
- CSV

## 10. Project Purpose

This software is developed for monitoring multiple Modbus devices from a single desktop application.

It can be used for testing and monitoring Modbus communication in:

- Building Management Systems (BMS)
- Energy Management Systems (EMS)
- HVAC Systems
- PLC Automation
- DDC Controllers
- Industrial Monitoring Systems

---

**Project:** Modbus 12-Display Monitor  
**Version:** 2.3  
**Developed Using:** Python