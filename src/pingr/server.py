"""Multi-client broadcast server supporting WebSocket (Render-ready) and raw TCP."""

import argparse
import os
import socket
import threading
from typing import Any, Callable

from websockets.exceptions import ConnectionClosed
from websockets.http11 import Response
from websockets.datastructures import Headers
from websockets.sync.server import ServerConnection, serve

REGISTER_PREFIX = "__REGISTER__:"


class _UsernameRegistryMixin:
    """Shared thread-safe username registration and broadcast logic."""

    def __init__(self, reply_fn: Callable[[int, str], str] | None = None) -> None:
        self.reply_fn = reply_fn
        self._running = threading.Event()
        self._client_counter = 0
        self._clients: dict[int, Any] = {}
        self._usernames: dict[int, str] = {}
        self._clients_lock = threading.Lock()

    @property
    def client_count(self) -> int:
        """Return the number of currently connected clients."""
        with self._clients_lock:
            return len(self._clients)

    def _remove_client(self, client_id: int) -> str | None:
        """Remove a client from the active registry and return its username if registered."""
        with self._clients_lock:
            self._clients.pop(client_id, None)
            return self._usernames.pop(client_id, None)

    def _register_username(self, client_id: int, username: str) -> tuple[bool, str]:
        """Register a unique username for a client (case-insensitive)."""
        clean_name = username.strip()
        if not clean_name:
            return False, "Username cannot be empty"

        with self._clients_lock:
            lowered = clean_name.casefold()
            for existing_id, existing_name in self._usernames.items():
                if existing_id != client_id and existing_name.casefold() == lowered:
                    return False, f"{clean_name} already exist"
            self._usernames[client_id] = clean_name
            return True, "__OK__"


class PingrServer(_UsernameRegistryMixin):
    """Multi-client raw TCP server that broadcasts incoming messages to all connected clients."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 5000,
        reply_fn: Callable[[int, str], str] | None = None,
    ) -> None:
        super().__init__(reply_fn=reply_fn)
        self.host = host
        self.port = port
        self._server_socket: socket.socket | None = None
        self._client_threads: list[threading.Thread] = []

    @property
    def bound_port(self) -> int:
        """Return the actual port the server is listening on."""
        if self._server_socket is None:
            return self.port
        return int(self._server_socket.getsockname()[1])

    def broadcast(self, message: str, exclude_client_id: int | None = None) -> None:
        """Send a newline-delimited message to all connected TCP clients."""
        payload = (message + "\n").encode("utf-8")
        with self._clients_lock:
            targets = [
                (cid, sock)
                for cid, sock in self._clients.items()
                if cid != exclude_client_id
            ]

        for cid, sock in targets:
            try:
                sock.sendall(payload)
            except OSError:
                self._remove_client(cid)

    def _handle_client(self, conn: socket.socket, addr: tuple[str, int], client_id: int) -> None:
        """Handle incoming messages from a single connected TCP client."""
        print(f"[Client #{client_id}] Connected from {addr[0]}:{addr[1]}")
        buffer = ""
        try:
            with conn:
                while self._running.is_set():
                    data = conn.recv(4096)
                    if not data:
                        break

                    buffer += data.decode("utf-8", errors="replace")
                    while "\n" in buffer:
                        line, buffer = buffer.split("\n", 1)
                        message = line.strip()
                        if not message:
                            continue

                        if message.startswith(REGISTER_PREFIX):
                            requested = message[len(REGISTER_PREFIX) :]
                            ok, response = self._register_username(client_id, requested)
                            reply = response if ok else f"__ERR__:{response}"
                            conn.sendall((reply + "\n").encode("utf-8"))
                            if ok:
                                self.broadcast(
                                    f"[{self._usernames[client_id]} joined]",
                                    exclude_client_id=client_id,
                                )
                            continue

                        print(f"[Client #{client_id}] Received: {message}")
                        formatted = (
                            self.reply_fn(client_id, message)
                            if self.reply_fn is not None
                            else message
                        )
                        self.broadcast(formatted)
        except OSError as exc:
            if self._running.is_set():
                print(f"[Client #{client_id}] Connection error: {exc}")
        finally:
            left_username = self._remove_client(client_id)
            print(f"[Client #{client_id}] Disconnected")
            if left_username and self._running.is_set():
                self.broadcast(f"[{left_username} left]")

    def start(self) -> None:
        """Bind and start listening for incoming TCP connections."""
        self._server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_socket.bind((self.host, self.port))
        self._server_socket.listen()
        self._server_socket.settimeout(0.5)
        self._running.set()
        print(f"[Server] TCP listening on {self.host}:{self.bound_port}")

    def serve_forever(self) -> None:
        """Accept TCP client connections until stopped."""
        if self._server_socket is None:
            self.start()

        assert self._server_socket is not None
        try:
            while self._running.is_set():
                try:
                    conn, addr = self._server_socket.accept()
                except TimeoutError:
                    continue
                except OSError:
                    break

                with self._clients_lock:
                    self._client_counter += 1
                    client_id = self._client_counter
                    self._clients[client_id] = conn

                thread = threading.Thread(
                    target=self._handle_client,
                    args=(conn, addr, client_id),
                    daemon=True,
                )
                self._client_threads.append(thread)
                thread.start()
        except KeyboardInterrupt:
            print("\n[Server] Shutting down...")
        finally:
            self.stop()

    def stop(self) -> None:
        """Stop accepting connections and close server and client sockets."""
        self._running.clear()
        with self._clients_lock:
            clients = list(self._clients.values())
            self._clients.clear()
            self._usernames.clear()

        for conn in clients:
            try:
                conn.close()
            except OSError:
                pass

        if self._server_socket is not None:
            try:
                self._server_socket.close()
            except OSError:
                pass
            self._server_socket = None


def _http_health_check(connection: ServerConnection, request: Any) -> Response | None:
    """Respond with HTTP 200 OK to plain HTTP health checks (e.g., Render)."""
    upgrade = request.headers.get("Upgrade", "").lower()
    if upgrade != "websocket":
        return Response(200, "OK", Headers([("Content-Type", "text/plain")]), b"pingr ok\n")
    return None


class PingrWSServer(_UsernameRegistryMixin):
    """Multi-client WebSocket server suitable for Render Web Services."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 5000,
        reply_fn: Callable[[int, str], str] | None = None,
    ) -> None:
        super().__init__(reply_fn=reply_fn)
        self.host = host
        self.port = port
        self._ws_server: Any = None

    @property
    def bound_port(self) -> int:
        """Return the actual port the WebSocket server is listening on."""
        if self._ws_server is None:
            return self.port
        return int(self._ws_server.socket.getsockname()[1])

    def broadcast(self, message: str, exclude_client_id: int | None = None) -> None:
        """Send a text frame to all connected WebSocket clients."""
        with self._clients_lock:
            targets = [
                (cid, ws)
                for cid, ws in self._clients.items()
                if cid != exclude_client_id
            ]

        for cid, ws in targets:
            try:
                ws.send(message)
            except (ConnectionClosed, OSError):
                self._remove_client(cid)

    def _handle_ws(self, ws: ServerConnection) -> None:
        """Handle a single WebSocket client connection."""
        with self._clients_lock:
            self._client_counter += 1
            client_id = self._client_counter
            self._clients[client_id] = ws

        print(f"[WS Client #{client_id}] Connected")
        try:
            for raw_message in ws:
                message = str(raw_message).strip()
                if not message:
                    continue

                if message.startswith(REGISTER_PREFIX):
                    requested = message[len(REGISTER_PREFIX) :]
                    ok, response = self._register_username(client_id, requested)
                    reply = response if ok else f"__ERR__:{response}"
                    ws.send(reply)
                    if ok:
                        self.broadcast(
                            f"[{self._usernames[client_id]} joined]",
                            exclude_client_id=client_id,
                        )
                    continue

                print(f"[WS Client #{client_id}] Received: {message}")
                formatted = (
                    self.reply_fn(client_id, message)
                    if self.reply_fn is not None
                    else message
                )
                self.broadcast(formatted)
        except (ConnectionClosed, OSError):
            pass
        finally:
            left_username = self._remove_client(client_id)
            print(f"[WS Client #{client_id}] Disconnected")
            if left_username and self._running.is_set():
                self.broadcast(f"[{left_username} left]")

    def start(self) -> None:
        """Bind and start the WebSocket server."""
        self._running.set()
        self._ws_server = serve(
            self._handle_ws,
            self.host,
            self.port,
            process_request=_http_health_check,
        )
        print(f"[Server] WebSocket listening on ws://{self.host}:{self.bound_port}")

    def serve_forever(self) -> None:
        """Run the WebSocket server until stopped."""
        if self._ws_server is None:
            self.start()
        assert self._ws_server is not None
        try:
            self._ws_server.serve_forever()
        except KeyboardInterrupt:
            print("\n[Server] Shutting down...")
        finally:
            self.stop()

    def stop(self) -> None:
        """Shut down the WebSocket server and close active connections."""
        self._running.clear()
        with self._clients_lock:
            clients = list(self._clients.values())
            self._clients.clear()
            self._usernames.clear()

        for ws in clients:
            try:
                ws.close()
            except Exception:
                pass

        if self._ws_server is not None:
            try:
                self._ws_server.shutdown()
            except Exception:
                pass
            self._ws_server = None


def main() -> None:
    default_port = int(os.environ.get("PORT", "5000"))
    default_host = "0.0.0.0" if "PORT" in os.environ else "127.0.0.1"

    parser = argparse.ArgumentParser(description="Multi-client Pingr broadcast server.")
    parser.add_argument("--host", default=default_host, help="Host to bind to")
    parser.add_argument("--port", type=int, default=default_port, help="Port to listen on")
    parser.add_argument("--tcp", action="store_true", help="Run raw TCP server instead of WebSocket")
    args = parser.parse_args()

    server: PingrServer | PingrWSServer
    if args.tcp:
        server = PingrServer(host=args.host, port=args.port)
    else:
        server = PingrWSServer(host=args.host, port=args.port)
    server.serve_forever()


if __name__ == "__main__":
    main()
