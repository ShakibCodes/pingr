"""Simple TCP client for connecting to the Pingr broadcast server."""

import argparse
import socket
import threading


class PingrClient:
    """TCP client that sends messages to the server and receives broadcasts."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 5000,
        name: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.name = name
        self.timeout = timeout
        self._socket: socket.socket | None = None
        self._buffer = ""

    def connect(self) -> None:
        """Connect to the TCP server."""
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if self.timeout is not None:
            self._socket.settimeout(self.timeout)
        self._socket.connect((self.host, self.port))

    def send_message(self, message: str) -> None:
        """Send a single newline-delimited message to the server."""
        if self._socket is None:
            raise RuntimeError("Client is not connected")
        payload = f"{self.name}: {message}" if self.name else message
        self._socket.sendall((payload + "\n").encode("utf-8"))

    def receive_reply(self) -> str | None:
        """Read the next newline-delimited message from the server, or None on EOF."""
        if self._socket is None:
            raise RuntimeError("Client is not connected")

        while "\n" not in self._buffer:
            data = self._socket.recv(4096)
            if not data:
                return None
            self._buffer += data.decode("utf-8", errors="replace")

        line, self._buffer = self._buffer.split("\n", 1)
        return line.strip()

    def close(self) -> None:
        """Close the client connection."""
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None

    def __enter__(self) -> "PingrClient":
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()


def prompt_username() -> str:
    """Prompt the user for a non-empty username."""
    while True:
        username = input("Enter your username: ").strip()
        if username:
            return username
        print("Username cannot be empty. Please try again.")


def _listen_for_replies(client: PingrClient, stop_event: threading.Event) -> None:
    """Continuously print incoming messages from the server until disconnected."""
    try:
        while not stop_event.is_set():
            reply = client.receive_reply()
            if reply is None:
                print("\n[Client] Server closed the connection.")
                stop_event.set()
                break
            print(f"\r{reply}\n> ", end="", flush=True)
    except OSError:
        if not stop_event.is_set():
            print("\n[Client] Disconnected from server.")
            stop_event.set()


def run_interactive(host: str, port: int, name: str | None) -> None:
    """Run an interactive terminal loop to send messages and display broadcasts."""
    if not name:
        try:
            name = prompt_username()
        except (EOFError, KeyboardInterrupt):
            print()
            return

    stop_event = threading.Event()
    with PingrClient(host=host, port=port, name=name) as client:
        print(
            f"[Client] Connected as '{name}' to {host}:{port}. "
            "Type a message and press Enter ('quit' to exit)."
        )
        listener = threading.Thread(
            target=_listen_for_replies,
            args=(client, stop_event),
            daemon=True,
        )
        listener.start()

        while not stop_event.is_set():
            try:
                text = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            if not text:
                continue
            if text.lower() in {"quit", "exit"}:
                break

            client.send_message(text)

        stop_event.set()


def main() -> None:
    parser = argparse.ArgumentParser(description="Simple TCP client for Pingr server.")
    parser.add_argument("--host", default="127.0.0.1", help="Server host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5000, help="Server port (default: 5000)")
    parser.add_argument("--name", default=None, help="Username (prompted if omitted)")
    args = parser.parse_args()

    run_interactive(host=args.host, port=args.port, name=args.name)


if __name__ == "__main__":
    main()
