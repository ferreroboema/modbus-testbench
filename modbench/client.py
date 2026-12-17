"""Modbus TCP client: background poller + one-shot read/write helpers."""
from __future__ import annotations

import json
import threading
import time

from pymodbus.client import ModbusTcpClient


def _client(cfg):
    # NOTE: retries=0 breaks pymodbus 3.7 sync client (truncated responses);
    # keep at least one retry.
    return ModbusTcpClient(
        cfg["host"], port=int(cfg["port"]),
        timeout=float(cfg["timeout"]), retries=1,
    )


def read_once(cfg):
    """Read according to cfg; never raises - returns a result dict."""
    t0 = time.perf_counter()
    res = {
        "ok": False, "error": None, "ts": time.time(), "elapsed_ms": None,
        "fc": int(cfg["fc"]), "start": int(cfg["address"]), "count": int(cfg["count"]),
        "values": [],
    }
    client = None
    try:
        client = _client(cfg)
        if not client.connect():
            raise ConnectionError(f"cannot connect to {cfg['host']}:{cfg['port']}")
        fc, addr, count, unit = int(cfg["fc"]), int(cfg["address"]), int(cfg["count"]), int(cfg["unit"])
        if fc == 3:
            rr = client.read_holding_registers(addr, count=count, slave=unit)
        elif fc == 4:
            rr = client.read_input_registers(addr, count=count, slave=unit)
        elif fc == 1:
            rr = client.read_coils(addr, count=count, slave=unit)
        elif fc == 2:
            rr = client.read_discrete_inputs(addr, count=count, slave=unit)
        else:
            raise ValueError(f"unsupported function code {fc}")
        if rr.isError():
            raise RuntimeError(str(rr))
        if fc in (1, 2):
            res["values"] = [bool(b) for b in rr.bits[:count]]
        else:
            res["values"] = [int(v) & 0xFFFF for v in rr.registers[:count]]
        res["ok"] = True
    except Exception as exc:  # noqa: BLE001
        res["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass
    res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
    return res


def write_once(cfg, fc, address, values):
    """One-shot write using the client connection settings in cfg."""
    t0 = time.perf_counter()
    res = {"ok": False, "error": None, "elapsed_ms": None, "fc": int(fc), "address": int(address)}
    client = None
    try:
        client = _client(cfg)
        if not client.connect():
            raise ConnectionError(f"cannot connect to {cfg['host']}:{cfg['port']}")
        unit = int(cfg["unit"])
        if fc == 6:
            rr = client.write_register(address, int(values[0]) & 0xFFFF, slave=unit)
        elif fc == 16:
            rr = client.write_registers(address, [int(v) & 0xFFFF for v in values], slave=unit)
        elif fc == 5:
            rr = client.write_coil(address, bool(values[0]), slave=unit)
        elif fc == 15:
            rr = client.write_coils(address, [bool(v) for v in values], slave=unit)
        else:
            raise ValueError(f"unsupported write function code {fc}")
        if rr.isError():
            raise RuntimeError(str(rr))
        res["ok"] = True
    except Exception as exc:  # noqa: BLE001
        res["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass
    res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
    return res


class ClientWorker:
    """Polls a target on a background thread while 'running' is True."""

    def __init__(self, default_cfg):
        self._lock = threading.Lock()
        self._cfg = dict(default_cfg)
        self._running = False
        self._result = None
        self._stats = {"ok": 0, "fail": 0}
        self._wake = threading.Event()
        self._stop_evt = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="modbus-client", daemon=True)
        self._thread.start()

    def configure(self, cfg):
        with self._lock:
            self._cfg = dict(cfg)
        self._wake.set()

    def start(self, cfg):
        self.configure(cfg)
        with self._lock:
            self._running = True
        self._wake.set()

    def stop(self):
        with self._lock:
            self._running = False
        self._wake.set()

    def read_now(self, cfg=None):
        if cfg is not None:
            self.configure(cfg)
        with self._lock:
            snapshot = dict(self._cfg)
        res = read_once(snapshot)
        with self._lock:
            self._result = res
            self._stats["ok" if res["ok"] else "fail"] += 1
        return res

    def status(self):
        with self._lock:
            result = None
            if self._result is not None:
                result = json.loads(json.dumps(self._result))
            return {
                "running": self._running,
                "config": dict(self._cfg),
                "result": result,
                "stats": dict(self._stats),
            }

    def _loop(self):
        while not self._stop_evt.is_set():
            with self._lock:
                running = self._running
                cfg = dict(self._cfg)
            if not running:
                self._wake.wait(0.25)
                self._wake.clear()
                continue
            res = read_once(cfg)
            with self._lock:
                self._result = res
                self._stats["ok" if res["ok"] else "fail"] += 1
            self._wake.wait(max(0.05, cfg["interval_ms"] / 1000.0))
            self._wake.clear()
