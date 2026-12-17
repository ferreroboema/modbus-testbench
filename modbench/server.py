"""Background Modbus TCP server (pymodbus) with live-editable datastore."""
from __future__ import annotations

import asyncio
import socket
import threading

from pymodbus.datastore import (
    ModbusSequentialDataBlock,
    ModbusServerContext,
    ModbusSlaveContext,
)
from pymodbus.server import ModbusTcpServer

BLOCK_TYPES = ("hr", "ir", "co", "di")
FC_OF_TYPE = {"hr": 3, "ir": 4, "co": 1, "di": 2}


class ServerController:
    def __init__(self):
        self.lock = threading.RLock()
        self.loop = None
        self.thread = None
        self.server = None
        self.context = None
        self.store = None
        self.running = False
        self.error = None
        self.bind = "0.0.0.0"
        self.port = 502
        self.sizes = {"hr": 1024, "ir": 1024, "co": 1024, "di": 1024}
        self.pending = []

    # ------------------------------------------------------------------ helpers
    def _in_range(self, typ, addr, count):
        size = self.sizes[typ]
        return addr >= 0 and count >= 1 and addr + count <= size

    @staticmethod
    def _zero(typ):
        return False if typ in ("co", "di") else 0

    @staticmethod
    def _check_bindable(bind, port):
        """Pre-flight bind check.

        On Windows pymodbus/asyncio listens with SO_REUSEADDR, which can
        silently succeed on a port another socket is already listening on.
        A plain probe socket catches that case. Returns an error string or None.
        """
        try:
            infos = socket.getaddrinfo(
                bind, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE
            )
        except socket.gaierror as exc:
            return f"Could not resolve bind address {bind}: {exc}"
        family, socktype, proto, _, sockaddr = infos[0]
        probe = socket.socket(family, socktype, proto)
        try:
            probe.bind(sockaddr)
            return None
        except OSError as exc:
            return f"Could not bind {bind}:{port} ({exc.strerror or exc})"
        finally:
            probe.close()

    def status(self):
        with self.lock:
            return {
                "running": self.running,
                "bind": self.bind,
                "port": self.port,
                "sizes": dict(self.sizes),
                "error": self.error,
                "pending": len(self.pending),
            }

    # ------------------------------------------------------------------ lifecycle
    def start(self, bind, port, sizes):
        with self.lock:
            if self.thread is not None and self.thread.is_alive():
                if self.running:
                    self.error = "Server is already running"
                    return False
                self.thread.join(timeout=2)
            bind_error = self._check_bindable(bind, port)
            if bind_error:
                self.error = bind_error
                return False
            store = ModbusSlaveContext(
                hr=ModbusSequentialDataBlock(0, [0] * sizes["hr"]),
                ir=ModbusSequentialDataBlock(0, [0] * sizes["ir"]),
                co=ModbusSequentialDataBlock(0, [False] * sizes["co"]),
                di=ModbusSequentialDataBlock(0, [False] * sizes["di"]),
                zero_mode=True,
            )
            context = ModbusServerContext(slaves=store, single=True)
            self.bind, self.port, self.sizes = bind, port, dict(sizes)
            self.context, self.store = context, store
            for w in self.pending:
                if self._in_range(w["type"], w["addr"], len(w["values"])):
                    store.setValues(FC_OF_TYPE[w["type"]], w["addr"], w["values"])
            self.pending = []
            self.error = None
            ready = threading.Event()
            self.thread = threading.Thread(
                target=self._run, args=(bind, port, context, ready),
                name="modbus-server", daemon=True,
            )
            self.thread.start()
        ready.wait(timeout=8)
        with self.lock:
            if not self.running and not self.error:
                self.error = "Server did not start (timeout)"
            return self.running

    def _run(self, bind, port, context, ready):
        loop = asyncio.new_event_loop()
        self.loop = loop
        asyncio.set_event_loop(loop)

        async def main():
            try:
                server = ModbusTcpServer(context=context, address=(bind, port))
                self.server = server
                ok = await server.listen()
                if not ok:
                    self.error = f"Could not listen on {bind}:{port} (port in use or permission denied)"
                    ready.set()
                    loop.stop()
                    return
                self.running = True
                ready.set()
                await server.serving
            except Exception as exc:  # noqa: BLE001
                self.error = f"{type(exc).__name__}: {exc}"
                ready.set()
                loop.stop()
            finally:
                self.running = False

        try:
            loop.create_task(main())
            loop.run_forever()
        finally:
            try:
                pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                for t in pending:
                    t.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            except Exception:  # noqa: BLE001
                pass
            try:
                loop.close()
            except Exception:  # noqa: BLE001
                pass

    def stop(self):
        with self.lock:
            loop, server, thread = self.loop, self.server, self.thread
        if loop is not None and not loop.is_closed():
            if server is not None:
                try:
                    asyncio.run_coroutine_threadsafe(server.shutdown(), loop).result(timeout=3)
                except Exception:  # noqa: BLE001
                    pass
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:  # noqa: BLE001
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=6)
        with self.lock:
            self.running = False
            self.loop = None
            self.server = None
            self.thread = None
            self.store = None
            self.context = None
            self.error = None
        return self.status()

    # ------------------------------------------------------------------ datastore
    def read_values(self, typ, start, count):
        if typ not in BLOCK_TYPES:
            raise ValueError("block type must be one of hr, ir, co, di")
        with self.lock:
            if not self.store:
                raise ValueError("Server is not running")
            if not self._in_range(typ, start, count):
                raise ValueError(
                    f"{start}..{start + count - 1} is outside the configured {typ} size ({self.sizes[typ]})"
                )
            vals = self.store.getValues(FC_OF_TYPE[typ], start, count)
            if typ in ("co", "di"):
                return [bool(v) for v in vals]
            return [int(v) & 0xFFFF for v in vals]

    def write_values(self, typ, addr, values):
        if typ not in BLOCK_TYPES:
            raise ValueError("block type must be one of hr, ir, co, di")
        if not isinstance(values, list) or not values:
            raise ValueError("values must be a non-empty list")
        if addr < 0:
            raise ValueError("address must be >= 0")
        if typ in ("hr", "ir"):
            clean = []
            for v in values:
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    raise ValueError("register values must be integers 0..65535")
                if isinstance(v, float):
                    if not v.is_integer():
                        raise ValueError("register values must be integers 0..65535")
                    v = int(v)
                if not -32768 <= v <= 65535:
                    raise ValueError("register value out of range (-32768..65535)")
                clean.append(v & 0xFFFF)
        else:
            clean = []
            for v in values:
                if isinstance(v, bool):
                    clean.append(v)
                elif isinstance(v, (int, float)) and v in (0, 1):
                    clean.append(bool(v))
                else:
                    raise ValueError("coil/discrete values must be booleans or 0/1")
        with self.lock:
            if not self.store:
                self.pending.append({"type": typ, "addr": addr, "values": clean})
                return "queued"
            if not self._in_range(typ, addr, len(clean)):
                raise ValueError(
                    f"{addr}..{addr + len(clean) - 1} is outside the configured {typ} size ({self.sizes[typ]})"
                )
            self.store.setValues(FC_OF_TYPE[typ], addr, clean)
            return "written"

    def clear(self):
        with self.lock:
            self.pending = []
            if self.store:
                for typ in BLOCK_TYPES:
                    self.store.setValues(FC_OF_TYPE[typ], 0, [self._zero(typ)] * self.sizes[typ])
                return "All blocks cleared"
            return "Server is not running: queued writes cleared (blocks start zeroed)"
