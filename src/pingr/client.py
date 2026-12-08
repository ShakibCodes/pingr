"""Terminal client for the Pingr broadcast chat server (WebSocket and TCP)."""

import argparse
import os
import shutil
import socket
import sys
import threading
import zlib
from typing import Any, TextIO

from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect as ws_connect

# Replace with your deployed Render WebSocket URL (e.g. "wss://pingr-server.onrender.com")
# before publishing to PyPI, or set the PINGR_URL environment variable.
DEFAULT_SERVER_URL = os.environ.get("PINGR_URL", "ws://127.0.0.1:5000")

RESET_COLOR = "\033[0m"
SELF_GREEN = "\033[92m"
LEAVE_RED = "\033[91m"
JOIN_YELLOW = "\033[93m"
REGISTER_PREFIX = "__REGISTER__:"
OTHER_COLORS = (
    "\033[96m",  # bright cyan
    "\033[93m",  # bright yellow
    "\033[95m",  # bright magenta
    "\033[94m",  # bright blue
    "\033[91m",  # bright red
    "\033[36m",  # cyan
    "\033[33m",  # yellow
    "\033[35m",  # magenta
)


def enable_ansi_colors() -> None:
    """Enable ANSI escape sequence processing on Windows consoles when available."""
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass


def get_username_color(username: str, self_username: str | None) -> str:
    """Return green for the local user and a deterministic non-green color for others."""
    if self_username is not None and username == self_username:
        return SELF_GREEN
    index = zlib.crc32(username.encode("utf-8")) % len(OTHER_COLORS)
    return OTHER_COLORS[index]


def format_colored_message(message: str, self_username: str | None) -> str:
    """Color only the username label, or system notices ('joined' in yellow, 'left' in red)."""
    if message.startswith("[") and message.endswith(" joined]"):
        return f"{JOIN_YELLOW}{message}{RESET_COLOR}"
    if message.startswith("[") and message.endswith(" left]"):
        return f"{LEAVE_RED}{message}{RESET_COLOR}"
    if ": " not in message:
        return message
    sender, body = message.split(": ", 1)
    color = get_username_color(sender, self_username)
    return f"{color}{sender}{RESET_COLOR}: {body}"


class PingrClient:
    """Raw TCP client that sends messages to the server and receives broadcasts."""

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
        """Connect to the TCP server and register username if configured."""
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if self.timeout is not None:
            self._socket.settimeout(self.timeout)
        self._socket.connect((self.host, self.port))
        if self.name:
            ok, err = self.register(self.name)
            if not ok:
                self.close()
                raise ValueError(err or f"{self.name} already exist")

    def register(self, username: str) -> tuple[bool, str | None]:
        """Request username registration with the server."""
        if self._socket is None:
            raise RuntimeError("Client is not connected")
        self._socket.sendall(f"{REGISTER_PREFIX}{username}\n".encode("utf-8"))
        reply = self.receive_reply()
        if reply == "__OK__":
            self.name = username
            return True, None
        if reply is not None and reply.startswith("__ERR__:"):
            return False, reply[len("__ERR__:") :]
        return False, reply or "Registration failed"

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


class PingrWSClient:
    """WebSocket client for connecting to local or Render-hosted Pingr servers."""

    def __init__(
        self,
        url: str = DEFAULT_SERVER_URL,
        name: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.url = url
        self.name = name
        self.timeout = timeout
        self._ws: Any = None

    def connect(self) -> None:
        """Connect to the WebSocket server and register username if configured."""
        self._ws = ws_connect(self.url, open_timeout=self.timeout or 10.0)
        if self.name:
            ok, err = self.register(self.name)
            if not ok:
                self.close()
                raise ValueError(err or f"{self.name} already exist")

    def register(self, username: str) -> tuple[bool, str | None]:
        """Request username registration with the server."""
        if self._ws is None:
            raise RuntimeError("Client is not connected")
        self._ws.send(f"{REGISTER_PREFIX}{username}")
        reply = self.receive_reply()
        if reply == "__OK__":
            self.name = username
            return True, None
        if reply is not None and reply.startswith("__ERR__:"):
            return False, reply[len("__ERR__:") :]
        return False, reply or "Registration failed"

    def send_message(self, message: str) -> None:
        """Send a single message to the WebSocket server."""
        if self._ws is None:
            raise RuntimeError("Client is not connected")
        payload = f"{self.name}: {message}" if self.name else message
        self._ws.send(payload)

    def receive_reply(self) -> str | None:
        """Read the next message from the WebSocket server, or None if closed."""
        if self._ws is None:
            raise RuntimeError("Client is not connected")
        try:
            msg = self._ws.recv(timeout=self.timeout)
            return str(msg).strip()
        except ConnectionClosed:
            return None

    def close(self) -> None:
        """Close the WebSocket connection."""
        if self._ws is not None:
            try:
                self._ws.close()
            except Exception:
                pass
            self._ws = None

    def __enter__(self) -> "PingrWSClient":
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()


class BottomPrompt:
    """Keeps the writing prompt pinned at the bottom row of the terminal screen."""

    def __init__(
        self,
        stream: TextIO | None = None,
        prompt: str = "> ",
        rows: int | None = None,
    ) -> None:
        self.stream: TextIO = stream if stream is not None else sys.stdout
        self.prompt = prompt
        self._fixed_rows = rows
        self._buffer: list[str] = []
        self._lock = threading.Lock()
        self._initialized = False

    def _get_rows(self) -> int:
        if self._fixed_rows is not None:
            return max(4, self._fixed_rows)
        return max(4, shutil.get_terminal_size((80, 24)).lines)

    @property
    def current_text(self) -> str:
        with self._lock:
            return "".join(self._buffer)

    def _redraw_prompt_locked(self, rows: int) -> None:
        text = "".join(self._buffer)
        self.stream.write(f"\033[{rows};1H\033[2K{self.prompt}{text}")
        self.stream.flush()

    def init_screen(self, header: str | None = None) -> None:
        """Set up the scroll region above the bottom row and draw the initial prompt."""
        with self._lock:
            rows = self._get_rows()
            self.stream.write(f"\033[1;{rows - 1}r\033[2J\033[1;1H")
            if header:
                self.stream.write(f"{header}\n")
            self.stream.write("\033[s")
            self._initialized = True
            self._redraw_prompt_locked(rows)

    def show_prompt(self) -> None:
        """Render the bottom input prompt at the bottom row."""
        with self._lock:
            self._redraw_prompt_locked(self._get_rows())

    def print_message(self, message: str) -> None:
        """Print a message in the upper scroll region while keeping the prompt at the bottom."""
        with self._lock:
            rows = self._get_rows()
            if self._initialized:
                self.stream.write(f"\033[1;{rows - 1}r\033[u{message}\n\033[s")
            else:
                self.stream.write(f"\r\033[2K{message}\n")
            self._redraw_prompt_locked(rows)

    def print_line(self, line: str) -> None:
        """Print a status line and restore the terminal scroll region."""
        with self._lock:
            rows = self._get_rows()
            if self._initialized:
                self.stream.write(f"\033[u{line}\n\033[r\033[{rows};1H\033[2K")
            else:
                self.stream.write(f"\r\033[2K{line}\n")
            self.stream.flush()

    def cleanup(self) -> None:
        """Reset the terminal scroll region on exit."""
        with self._lock:
            if self._initialized:
                rows = self._get_rows()
                self.stream.write(f"\033[r\033[{rows};1H\033[2K\n")
                self.stream.flush()
                self._initialized = False

    def handle_key(self, ch: str) -> str | None:
        """Process a single keypress; return submitted text on Enter, or None otherwise."""
        if ch in {"\r", "\n"}:
            with self._lock:
                submitted = "".join(self._buffer).strip()
                self._buffer.clear()
                self._redraw_prompt_locked(self._get_rows())
            return submitted

        if ch in {"\x08", "\x7f"}:  # Backspace / Delete
            with self._lock:
                if self._buffer:
                    self._buffer.pop()
                    self._redraw_prompt_locked(self._get_rows())
            return None

        if ch == "\x03":  # Ctrl+C
            raise KeyboardInterrupt

        if ch == "\x04":  # Ctrl+D
            raise EOFError

        if ch and ch.isprintable():
            with self._lock:
                self._buffer.append(ch)
                self._redraw_prompt_locked(self._get_rows())

        return None


def prompt_username() -> str:
    """Prompt the user for a non-empty username."""
    while True:
        username = input("Enter your username: ").strip()
        if username:
            return username
        print("Username cannot be empty. Please try again.")


def _read_key() -> str:
    """Read a single character from stdin (blocking)."""
    if os.name == "nt":
        import msvcrt

        ch = msvcrt.getwch()
        if ch in {"\x00", "\xe0"}:
            msvcrt.getwch()
            return ""
        return ch

    import termios
    import tty

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        return sys.stdin.read(1)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)


def _listen_for_replies(
    client: PingrClient | PingrWSClient,
    stop_event: threading.Event,
    ui: BottomPrompt,
) -> None:
    """Continuously print incoming messages above the bottom prompt until disconnected."""
    try:
        while not stop_event.is_set():
            reply = client.receive_reply()
            if reply is None:
                ui.print_line("[Client] Server closed the connection.")
                stop_event.set()
                break
            formatted = format_colored_message(reply, client.name)
            ui.print_message(formatted)
    except (OSError, ConnectionClosed):
        if not stop_event.is_set():
            ui.print_line("[Client] Disconnected from server.")
            stop_event.set()


def run_interactive(
    url: str = DEFAULT_SERVER_URL,
    host: str = "127.0.0.1",
    port: int = 5000,
    name: str | None = None,
    use_tcp: bool = False,
) -> None:
    """Run an interactive terminal loop with a bottom-pinned writing area."""
    enable_ansi_colors()
    stop_event = threading.Event()
    ui = BottomPrompt()

    client: PingrClient | PingrWSClient
    if use_tcp:
        client = PingrClient(host=host, port=port, name=None)
        target_label = f"{host}:{port}"
    else:
        client = PingrWSClient(url=url, name=None)
        target_label = url

    with client:
        while True:
            if not name:
                try:
                    name = prompt_username()
                except (EOFError, KeyboardInterrupt):
                    print()
                    return

            ok, err = client.register(name)
            if ok:
                break
            print(err or f"{name} already exist")
            name = None

        banner = (
            f"[Client] Connected as '{name}' to {target_label}. "
            "Type a message and press Enter ('quit' to exit)."
        )
        if sys.stdin.isatty():
            ui.init_screen(header=banner)
        else:
            print(banner)

        listener = threading.Thread(
            target=_listen_for_replies,
            args=(client, stop_event, ui),
            daemon=True,
        )
        listener.start()

        try:
            if not sys.stdin.isatty():
                while not stop_event.is_set():
                    line = sys.stdin.readline()
                    if not line:
                        break
                    text = line.strip()
                    if not text:
                        continue
                    if text.lower() in {"quit", "exit"}:
                        break
                    client.send_message(text)
            else:
                while not stop_event.is_set():
                    try:
                        ch = _read_key()
                    except (EOFError, KeyboardInterrupt):
                        break

                    if not ch:
                        continue

                    submitted = ui.handle_key(ch)
                    if not submitted:
                        continue
                    if submitted.lower() in {"quit", "exit"}:
                        break

                    client.send_message(submitted)
        finally:
            stop_event.set()
            ui.cleanup()


def main() -> None:
    parser = argparse.ArgumentParser(description="Pingr terminal chat client.")
    parser.add_argument(
        "--url",
        default=DEFAULT_SERVER_URL,
        help=f"WebSocket server URL (default: {DEFAULT_SERVER_URL})",
    )
    parser.add_argument("--host", default="127.0.0.1", help="TCP host (with --tcp)")
    parser.add_argument("--port", type=int, default=5000, help="TCP port (with --tcp)")
    parser.add_argument("--tcp", action="store_true", help="Use raw TCP instead of WebSocket")
    parser.add_argument("--name", default=None, help="Username (prompted if omitted)")
    args = parser.parse_args()

    run_interactive(
        url=args.url,
        host=args.host,
        port=args.port,
        name=args.name,
        use_tcp=args.tcp,
    )


if __name__ == "__main__":
    main()
