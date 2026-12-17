# Modbus TCP Test Bench

A small, generic local web app (Python + pymodbus + Flask) that gives you a
**configurable Modbus TCP server** and a **configurable Modbus TCP client** in
one page. It is stateless: no config file is created and nothing is saved
between runs, so it can be dropped anywhere and reused for any Modbus TCP device
(holding/input registers, coils, discrete inputs). Values are shown as raw
word/bit arrays with decimal and hex.

## Features

- **In-app Help & quick start** panel at the top of the page covering the
  simulator, external masters/devices, addressing, value formats, limits and
  troubleshooting.
- **Server (slave simulator)**: start/stop on any bind address and port, set
  the size of each block (hr, ir, co, di), edit values live in a table, or
  queue writes while stopped.
- **Client (master poller)**: one-shot read or background polling with
  configurable host, port, unit ID, function code (FC1/2/3/4), start address,
  quantity, interval and timeout. Also supports one-shot writes (FC5/6/15/16).
- No project-specific presets, scenarios, database or config file: every
  address/value is entered directly in the UI. Modbus addresses are 0-based
  (e.g. `40601` is entered as `600`, `40001` as `0`).

## Run

PowerShell, from this folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open <http://127.0.0.1:8000>. Stop with `Ctrl+C`.

Optional environment variables: `MODBENCH_HOST` (UI bind, default `127.0.0.1`)
and `MODBENCH_PORT` (UI port, default `8000`).

> Binding TCP port **502** works here without elevation on this PC, but if the
> port is already in use either stop the other program or use a high port
> (e.g. `15020`) on both ends. If a PLC connects to the PC server, allow
> `python.exe` / the port through Windows and endpoint firewall.

## Using the Server panel

1. Set **Bind address** / **Port** (default `0.0.0.0:502`), optionally adjust
   **Block sizes**, click **Start server**.
2. Choose a tab (`Holding registers`, `Input registers`, `Coils`,
   `Discrete inputs`), set **Start address** / **Count**, click **Load**.
3. Edit cells (registers accept decimal, negative int16, or `0x` hex; bits use
   checkboxes) and click **Write changes**. Writes sent while stopped are
   queued and applied on the next start.
4. **Clear all blocks** zeroes the datastore (or clears queued writes).

## Using the Client panel

1. Enter **Host**, **Port**, **Unit ID**, **Function**, **Start address**,
   **Count**, **Interval (ms)** and **Timeout (s)**. **Host** is the target
   device's actual IP/hostname — `127.0.0.1` works only for a server running on
   this same PC (e.g. this bench's own simulator, bound to `0.0.0.0` or
   `127.0.0.1`).
2. **Read once** does a single request; **Start polling** repeats every
   interval; **Stop polling** ends it. The header shows `OK`/`Fail` counters
   and the table lists each address with value and hex.
3. The **Write** row sends FC5/6/15/16 to the same host settings. Coil values
   are `0`/`1`; register values are decimal or `0x` hex, comma separated for
   multi-writes.

Example: to verify an external PLC server holding map at `40001` with 12
registers, point the client at the PLC IP, port `502`, FC3, address `0`, count
`12`. To simulate an external PLC client that reads `40601..40612`, start the
server simulator, write registers `600..611` with the values it expects, and
point the PLC at this PC's IP and port.

## Layout

```
modbus-testbench/
  app.py                 Flask app + JSON API (no persistence)
  modbench/
    server.py            background pymodbus TCP server + datastore control
    client.py            pymodbus poller / one-shot read + write
  templates/index.html   single-page UI
  static/style.css
  static/app.js          front-end logic (no external dependencies)
```

Notes: pymodbus is pinned to 3.7.4 (the server/client lifecycle calls used here
match that version); the client keeps `retries>=1` because `retries=0` breaks
sync responses in that release.
