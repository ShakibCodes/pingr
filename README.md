# Pingr — Simple Multi-Client Python Broadcast Server & Client

A lightweight TCP server-client chat architecture built with Python's standard library (`socket` and `threading`). Multiple clients can connect concurrently, send messages to the server, and every connected client receives the broadcasted messages.

## Files

- `server.py` — Multi-threaded TCP server (`PingrServer`) that tracks connected clients and broadcasts every incoming message to all connected clients.
- `client.py` — TCP client (`PingrClient`) with an interactive CLI and context-manager API.
- `test_server_client.py` — Unit tests verifying multi-client broadcasting and server message formatting.

## Usage

### 1. Start the Server

```bash
python server.py
```

Optional flags:
- `--host` (default: `127.0.0.1`)
- `--port` (default: `5000`)

### 2. Start Multiple Clients

Open two or more separate terminals and run:

```bash
python client.py
```

It will prompt you for a username (or you can pass `--name Alice` directly). Every message you send will be displayed with your username on your screen as well as everyone else's screen. Type `quit` or `exit` to disconnect.

## Run Tests

```bash
python -m unittest -v test_server_client.py
```
