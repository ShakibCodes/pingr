"""Multi-client TCP chat/broadcast server using sockets and threads."""

import argparse
import socket
import threading
from typing import Callable


REGISTER_PREFIX = "__REGISTER__:"


class PingrServer:
    """Multi-client TCP server that broadcasts incoming messages to all connected clients."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 5000,
        reply_fn: Callable[[int, str], str] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.reply_fn = reply_fn
        self._server_socket: socket.socket | None = None
        self._running = threading.Event()
        self._client_counter = 0
        self._clients: dict[int, socket.socket] = {}
        self._usernames: dict[int, str] = {}
        self._clients_lock = threading.Lock()
        self._client_threads: list[threading.Thread] = []

    @property
    def bound_port(self) -> int:
        """Return the actual port the server is listening on."""
        if self._server_socket is None:
            return self.port
        return int(self._server_socket.getsockname()[1])

    @property
    def client_count(self) -> int:
        """Return the number of currently connected clients."""
        with self._clients_lock:
            return len(self._clients)

    def broadcast(self, message: str, exclude_client_id: int | None = None) -> None:
        """Send a newline-delimited message to all connected clients."""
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

    def _handle_client(self, conn: socket.socket, addr: tuple[str, int], client_id: int) -> None:
        """Handle incoming messages from a single connected client and broadcast them."""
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
                        if self.reply_fn is not None:
                            formatted = self.reply_fn(client_id, message)
                        else:
                            formatted = message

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
        """Bind and start listening for incoming client connections."""
        self._server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_socket.bind((self.host, self.port))
        self._server_socket.listen()
        self._server_socket.settimeout(0.5)
        self._running.set()
        print(f"[Server] Listening on {self.host}:{self.bound_port}")

    def serve_forever(self) -> None:
        """Accept client connections until stopped."""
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-client TCP broadcast server.")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind to (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5000, help="Port to listen on (default: 5000)")
    args = parser.parse_args()

    server = PingrServer(host=args.host, port=args.port)
    server.serve_forever()


if __name__ == "__main__":
    main()
