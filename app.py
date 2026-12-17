"""Modbus TCP Test Bench - generic, stateless Flask UI + pymodbus server/client.

Run:  python app.py   ->  http://127.0.0.1:8000
Nothing is written to disk: settings live only for the lifetime of this process.
"""
from __future__ import annotations

import logging
import os

from flask import Flask, jsonify, render_template, request

from modbench.client import ClientWorker, write_once
from modbench.server import BLOCK_TYPES, ServerController

logging.getLogger("pymodbus").setLevel(logging.CRITICAL)
logging.getLogger("werkzeug").setLevel(logging.WARNING)

HOST = os.environ.get("MODBENCH_HOST", "127.0.0.1")
PORT = int(os.environ.get("MODBENCH_PORT", "8000"))

DEFAULT_SERVER = {
    "bind": "0.0.0.0",
    "port": 502,
    "sizes": {"hr": 1024, "ir": 1024, "co": 1024, "di": 1024},
}

DEFAULT_CLIENT = {
    "host": "127.0.0.1",
    "port": 502,
    "unit": 1,
    "fc": 3,
    "address": 0,
    "count": 12,
    "interval_ms": 1000,
    "timeout": 2.0,
}


# ------------------------------------------------------------------ validation
def validate_sizes(raw):
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("sizes must be an object with hr/ir/co/di")
    out = {}
    for t in BLOCK_TYPES:
        try:
            n = int(raw.get(t, DEFAULT_SERVER["sizes"][t]))
        except (TypeError, ValueError):
            raise ValueError(f"size for {t} is not an integer")
        if not 1 <= n <= 65536:
            raise ValueError(f"size for {t} must be 1..65536")
        out[t] = n
    return out


def validate_port(v, what="port"):
    try:
        p = int(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be an integer")
    if not 1 <= p <= 65535:
        raise ValueError(f"{what} must be 1..65535")
    return p


def normalize_client_config(raw, base=None):
    out = dict(DEFAULT_CLIENT)
    if base:
        out.update(base)
    if isinstance(raw, dict):
        for k in DEFAULT_CLIENT:
            if k in raw:
                out[k] = raw[k]
    out["host"] = str(out["host"]).strip() or "127.0.0.1"
    out["port"] = validate_port(out["port"], "client port")
    try:
        out["unit"] = int(out["unit"])
    except (TypeError, ValueError):
        raise ValueError("unit id must be an integer 0..255")
    if not 0 <= out["unit"] <= 255:
        raise ValueError("unit id must be 0..255")
    try:
        out["fc"] = int(out["fc"])
    except (TypeError, ValueError):
        raise ValueError("fc must be 1, 2, 3 or 4")
    if out["fc"] not in (1, 2, 3, 4):
        raise ValueError("fc must be 1, 2, 3 or 4")
    try:
        out["address"] = int(out["address"])
    except (TypeError, ValueError):
        raise ValueError("start address must be an integer")
    if not 0 <= out["address"] <= 65535:
        raise ValueError("start address must be 0..65535")
    try:
        out["count"] = int(out["count"])
    except (TypeError, ValueError):
        raise ValueError("quantity must be an integer")
    max_count = 125 if out["fc"] in (3, 4) else 2000
    if not 1 <= out["count"] <= max_count:
        raise ValueError(f"quantity must be 1..{max_count} for FC{out['fc']}")
    try:
        out["interval_ms"] = int(out["interval_ms"])
    except (TypeError, ValueError):
        raise ValueError("interval must be an integer")
    if out["interval_ms"] < 50:
        raise ValueError("interval must be >= 50 ms")
    try:
        out["timeout"] = float(out["timeout"])
    except (TypeError, ValueError):
        raise ValueError("timeout must be a number")
    if not 0.1 <= out["timeout"] <= 60:
        raise ValueError("timeout must be 0.1..60 s")
    return out


client_worker = ClientWorker(DEFAULT_CLIENT)
server_controller = ServerController()

app = Flask(__name__)


def error_response(message, code=400):
    return jsonify({"error": message}), code


# ------------------------------------------------------------------ routes: UI
@app.get("/")
def index():
    return render_template("index.html")


# ------------------------------------------------------------------ routes: server
@app.get("/api/server/status")
def api_server_status():
    return jsonify(server_controller.status())


@app.post("/api/server/start")
def api_server_start():
    data = request.get_json(silent=True) or {}
    base = server_controller.status()
    try:
        bind = str(data.get("bind", base["bind"]) or "0.0.0.0").strip() or "0.0.0.0"
        port = validate_port(data.get("port", base["port"]), "server port")
        sizes = validate_sizes(data.get("sizes", base["sizes"]))
    except (TypeError, ValueError) as exc:
        return error_response(f"Invalid config: {exc}")
    server_controller.start(bind, port, sizes)
    st = server_controller.status()
    if st["running"]:
        return jsonify(st)
    return jsonify(st), 400


@app.post("/api/server/stop")
def api_server_stop():
    return jsonify(server_controller.stop())


@app.get("/api/server/values")
def api_server_values():
    try:
        typ = request.args.get("type", "hr")
        start = int(request.args.get("start", "0"))
        count = int(request.args.get("count", "32"))
    except (TypeError, ValueError):
        return error_response("start and count must be integers")
    if count < 1 or count > 500:
        return error_response("count must be 1..500")
    try:
        values = server_controller.read_values(typ, start, count)
    except ValueError as exc:
        return error_response(str(exc))
    return jsonify({"type": typ, "start": start, "count": count, "values": values})


@app.post("/api/server/write")
def api_server_write():
    data = request.get_json(silent=True) or {}
    try:
        typ = str(data.get("type", "hr"))
        addr = int(data.get("addr", 0))
        values = data.get("values")
        result = server_controller.write_values(typ, addr, values)
    except (TypeError, ValueError) as exc:
        return error_response(str(exc))
    return jsonify({"result": result, "type": typ, "addr": addr, "values": values})


@app.post("/api/server/clear")
def api_server_clear():
    return jsonify({"message": server_controller.clear()})


# ------------------------------------------------------------------ routes: client
@app.get("/api/client/status")
def api_client_status():
    return jsonify(client_worker.status())


@app.post("/api/client/start")
def api_client_start():
    data = request.get_json(silent=True) or {}
    try:
        cfg = normalize_client_config(data, client_worker.status()["config"])
    except (TypeError, ValueError) as exc:
        return error_response(str(exc))
    client_worker.start(cfg)
    return jsonify(client_worker.status())


@app.post("/api/client/stop")
def api_client_stop():
    client_worker.stop()
    return jsonify(client_worker.status())


@app.post("/api/client/read")
def api_client_read():
    data = request.get_json(silent=True) or {}
    try:
        cfg = normalize_client_config(data, client_worker.status()["config"])
    except (TypeError, ValueError) as exc:
        return error_response(str(exc))
    client_worker.read_now(cfg)
    return jsonify(client_worker.status())


@app.post("/api/client/write")
def api_client_write():
    data = request.get_json(silent=True) or {}
    try:
        fc = int(data.get("fc"))
        address = int(data.get("address"))
        values = data.get("values")
    except (TypeError, ValueError):
        return error_response("fc and address must be integers")
    if fc not in (5, 6, 15, 16):
        return error_response("fc must be 5, 6, 15 or 16")
    if not 0 <= address <= 65535:
        return error_response("address must be 0..65535")
    if not isinstance(values, list) or not values:
        return error_response("values must be a non-empty list")
    try:
        if fc in (5, 15):
            clean = []
            for v in values:
                if isinstance(v, bool):
                    clean.append(v)
                elif isinstance(v, (int, float)) and v in (0, 1):
                    clean.append(bool(v))
                else:
                    raise ValueError("coil values must be booleans or 0/1")
        else:
            clean = []
            for v in values:
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not float(v).is_integer():
                    raise ValueError("register values must be integers 0..65535")
                iv = int(v)
                if not 0 <= iv <= 65535:
                    raise ValueError("register values must be 0..65535")
                clean.append(iv)
    except ValueError as exc:
        return error_response(str(exc))
    if fc in (5, 6) and len(clean) != 1:
        return error_response(f"FC{fc} writes exactly one value")
    if fc == 16 and len(clean) > 123:
        return error_response("FC16 supports at most 123 registers per request")
    if fc == 15 and len(clean) > 1968:
        return error_response("FC15 supports at most 1968 coils per request")
    try:
        # `fc`, `address` and `values` describe the write, not the poll config.
        conn_data = {k: v for k, v in data.items() if k not in ("fc", "address", "values")}
        cfg = normalize_client_config(conn_data, client_worker.status()["config"])
    except (TypeError, ValueError) as exc:
        return error_response(str(exc))
    client_worker.configure(cfg)
    res = write_once(cfg, fc, address, clean)
    if res["ok"]:
        res["message"] = f"Wrote FC{fc} at {address} ({len(clean)} value{'s' if len(clean) != 1 else ''})"
    else:
        res["message"] = res.get("error")
    return jsonify(res), (200 if res["ok"] else 502)


if __name__ == "__main__":
    print(f"Modbus TCP Test Bench: http://{HOST}:{PORT}")
    app.run(host=HOST, port=PORT, threaded=True, use_reloader=False)
