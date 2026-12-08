"""Tests for the multi-client TCP broadcast server and client."""

import io
import threading
import time
import unittest

from unittest.mock import patch

from client import (
    JOIN_YELLOW,
    LEAVE_RED,
    OTHER_COLORS,
    RESET_COLOR,
    SELF_GREEN,
    BottomPrompt,
    PingrClient,
    PingrWSClient,
    format_colored_message,
    prompt_username,
)
from server import PingrServer, PingrWSServer


def wait_for_clients(server: PingrServer, expected: int, timeout: float = 2.0) -> None:
    """Wait until the server has accepted and registered `expected` clients."""
    deadline = time.monotonic() + timeout
    while server.client_count < expected and time.monotonic() < deadline:
        time.sleep(0.01)


def receive_chat_message(client: PingrClient) -> str | None:
    """Read the next non-join message from the server."""
    while True:
        msg = client.receive_reply()
        if msg is None or not (msg.startswith("[") and msg.endswith(" joined]")):
            return msg


class TestServerClient(unittest.TestCase):
    def setUp(self) -> None:
        self.server = PingrServer(host="127.0.0.1", port=0)
        self.server.start()
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()
        self.port = self.server.bound_port

    def tearDown(self) -> None:
        self.server.stop()
        self.server_thread.join(timeout=2)

    def test_broadcast_message_to_all_clients(self) -> None:
        with (
            PingrClient(host="127.0.0.1", port=self.port, name="Alice", timeout=2.0) as alice,
            PingrClient(host="127.0.0.1", port=self.port, name="Bob", timeout=2.0) as bob,
            PingrClient(host="127.0.0.1", port=self.port, name="Charlie", timeout=2.0) as charlie,
        ):
            wait_for_clients(self.server, 3)
            self.assertEqual(self.server.client_count, 3)

            alice.send_message("hello everyone")

            alice_msg = receive_chat_message(alice)
            bob_msg = receive_chat_message(bob)
            charlie_msg = receive_chat_message(charlie)

            self.assertEqual(alice_msg, "Alice: hello everyone")
            self.assertEqual(bob_msg, "Alice: hello everyone")
            self.assertEqual(charlie_msg, "Alice: hello everyone")

            bob.send_message("hi Alice!")
            self.assertEqual(alice.receive_reply(), "Bob: hi Alice!")
            self.assertEqual(bob.receive_reply(), "Bob: hi Alice!")
            self.assertEqual(charlie.receive_reply(), "Bob: hi Alice!")

    def test_concurrent_clients_all_receive_all_messages(self) -> None:
        expected_total = 3
        received: dict[str, list[str]] = {"Alice": [], "Bob": [], "Charlie": []}

        with (
            PingrClient(host="127.0.0.1", port=self.port, name="Alice", timeout=2.0) as alice,
            PingrClient(host="127.0.0.1", port=self.port, name="Bob", timeout=2.0) as bob,
            PingrClient(host="127.0.0.1", port=self.port, name="Charlie", timeout=2.0) as charlie,
        ):
            wait_for_clients(self.server, 3)
            self.assertEqual(self.server.client_count, 3)

            alice.send_message("msg1")
            bob.send_message("msg2")
            charlie.send_message("msg3")

            for name, client in [("Alice", alice), ("Bob", bob), ("Charlie", charlie)]:
                for _ in range(expected_total):
                    msg = receive_chat_message(client)
                    self.assertIsNotNone(msg)
                    assert msg is not None
                    received[name].append(msg)

        for name in ("Alice", "Bob", "Charlie"):
            joined = "\n".join(received[name])
            self.assertIn("Alice: msg1", joined)
            self.assertIn("Bob: msg2", joined)
            self.assertIn("Charlie: msg3", joined)

    def test_custom_reply_function(self) -> None:
        custom_server = PingrServer(
            host="127.0.0.1",
            port=0,
            reply_fn=lambda cid, msg: f"ACK({cid}): {msg.upper()}",
        )
        custom_server.start()
        thread = threading.Thread(target=custom_server.serve_forever, daemon=True)
        thread.start()
        try:
            with (
                PingrClient(host="127.0.0.1", port=custom_server.bound_port, timeout=2.0) as c1,
                PingrClient(host="127.0.0.1", port=custom_server.bound_port, timeout=2.0) as c2,
            ):
                wait_for_clients(custom_server, 2)
                self.assertEqual(custom_server.client_count, 2)

                c1.send_message("hello world")
                self.assertEqual(c1.receive_reply(), "ACK(1): HELLO WORLD")
                self.assertEqual(c2.receive_reply(), "ACK(1): HELLO WORLD")
        finally:
            custom_server.stop()
            thread.join(timeout=2)

    def test_prompt_username_rejects_empty_input(self) -> None:
        with patch("builtins.input", side_effect=["", "   ", "Alice"]):
            self.assertEqual(prompt_username(), "Alice")

    def test_username_label_coloring_only_colors_label(self) -> None:
        msg = "Alice: hello world"
        alice_view = format_colored_message(msg, self_username="Alice")
        bob_view = format_colored_message(msg, self_username="Bob")

        self.assertEqual(alice_view, f"{SELF_GREEN}Alice{RESET_COLOR}: hello world")
        self.assertTrue(bob_view.endswith(f"{RESET_COLOR}: hello world"))
        self.assertFalse(bob_view.startswith(SELF_GREEN))
        self.assertTrue(any(bob_view.startswith(color) for color in OTHER_COLORS))

        bob_msg = "Bob: hi there"
        self.assertEqual(
            format_colored_message(bob_msg, self_username="Bob"),
            f"{SELF_GREEN}Bob{RESET_COLOR}: hi there",
        )
        self.assertFalse(
            format_colored_message(bob_msg, self_username="Alice").startswith(SELF_GREEN)
        )

    def test_different_other_users_can_have_different_colors(self) -> None:
        colors = {
            format_colored_message(f"{name}: hi", self_username="Me").split(name)[0]
            for name in ("Alice", "Bob", "Charlie", "Dave")
        }
        self.assertGreater(len(colors), 1)
        self.assertNotIn(SELF_GREEN, colors)

    def test_bottom_prompt_preserves_typing_when_message_arrives(self) -> None:
        stream = io.StringIO()
        ui = BottomPrompt(stream=stream, rows=24)
        ui.init_screen(header="Connected")

        for ch in "hel":
            self.assertIsNone(ui.handle_key(ch))
        self.assertEqual(ui.current_text, "hel")

        # Incoming message arrives while user is mid-typing
        ui.print_message("Bob: hey!")
        output = stream.getvalue()
        self.assertIn("\033[1;23r", output)
        self.assertIn("\033[uBob: hey!\n\033[s", output)
        self.assertIn("\033[24;1H\033[2K> hel", output)
        self.assertEqual(ui.current_text, "hel")

        # User finishes typing and presses Enter
        self.assertIsNone(ui.handle_key("l"))
        self.assertIsNone(ui.handle_key("o"))
        submitted = ui.handle_key("\r")
        self.assertEqual(submitted, "hello")
        self.assertEqual(ui.current_text, "")

    def test_duplicate_username_rejected_and_reusable_after_leave(self) -> None:
        with PingrClient(host="127.0.0.1", port=self.port, name="Alice", timeout=2.0):
            with self.assertRaises(ValueError) as ctx:
                PingrClient(host="127.0.0.1", port=self.port, name="Alice", timeout=2.0).connect()
            self.assertEqual(str(ctx.exception), "Alice already exist")

            with self.assertRaises(ValueError) as ctx_case:
                PingrClient(host="127.0.0.1", port=self.port, name="alice", timeout=2.0).connect()
            self.assertEqual(str(ctx_case.exception), "alice already exist")

        # Wait briefly for server to process Alice's disconnect before reusing name
        deadline = time.monotonic() + 2.0
        while self.server.client_count > 0 and time.monotonic() < deadline:
            time.sleep(0.01)

        with PingrClient(host="127.0.0.1", port=self.port, name="Alice", timeout=2.0) as alice_again:
            alice_again.send_message("back!")
            self.assertEqual(alice_again.receive_reply(), "Alice: back!")

    def test_leave_notification_broadcast_and_red_formatting(self) -> None:
        with PingrClient(host="127.0.0.1", port=self.port, name="Bob", timeout=2.0) as bob:
            with PingrClient(host="127.0.0.1", port=self.port, name="Alice", timeout=2.0):
                wait_for_clients(self.server, 2)
                self.assertEqual(bob.receive_reply(), "[Alice joined]")

            leave_msg = bob.receive_reply()
            self.assertEqual(leave_msg, "[Alice left]")
            assert leave_msg is not None
            self.assertEqual(
                format_colored_message(leave_msg, self_username="Bob"),
                f"{LEAVE_RED}[Alice left]{RESET_COLOR}",
            )

    def test_join_notification_broadcast_and_yellow_formatting(self) -> None:
        with PingrClient(host="127.0.0.1", port=self.port, name="Bob", timeout=2.0) as bob:
            with PingrClient(host="127.0.0.1", port=self.port, name="Alice", timeout=2.0):
                join_msg = bob.receive_reply()
                self.assertEqual(join_msg, "[Alice joined]")
                assert join_msg is not None
                self.assertEqual(
                    format_colored_message(join_msg, self_username="Bob"),
                    f"{JOIN_YELLOW}[Alice joined]{RESET_COLOR}",
                )

    def test_websocket_server_and_clients_end_to_end(self) -> None:
        ws_server = PingrWSServer(host="127.0.0.1", port=0)
        ws_server.start()
        ws_thread = threading.Thread(target=ws_server.serve_forever, daemon=True)
        ws_thread.start()
        url = f"ws://127.0.0.1:{ws_server.bound_port}"
        try:
            with PingrWSClient(url=url, name="Bob", timeout=2.0) as bob:
                with self.assertRaises(ValueError) as ctx:
                    PingrWSClient(url=url, name="Bob", timeout=2.0).connect()
                self.assertEqual(str(ctx.exception), "Bob already exist")

                with PingrWSClient(url=url, name="Alice", timeout=2.0) as alice:
                    self.assertEqual(bob.receive_reply(), "[Alice joined]")
                    alice.send_message("hello via ws")
                    self.assertEqual(bob.receive_reply(), "Alice: hello via ws")
                    self.assertEqual(alice.receive_reply(), "Alice: hello via ws")

                self.assertEqual(bob.receive_reply(), "[Alice left]")
        finally:
            ws_server.stop()
            ws_thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
