# Pingr — Terminal Multi-Client Chat

A PyPI-packaged terminal broadcast chat (`pip install pingr` / `pingr`) with:
- Unique usernames (`{username} already exist` if taken)
- Colored username labels (green for yourself, distinct colors for others)
- Yellow `[username joined]` and red `[username left]` notices
- Bottom-pinned `> ` writing area
- Render-ready WebSocket server (`PingrWSServer`) + raw TCP fallback (`PingrServer`)

## Quick Start (Local)

1. Install locally in editable mode:
   ```bash
   pip install -e .
   ```
2. Start the server in one terminal:
   ```bash
   pingr-server
   ```
3. Run the client in two or more terminals:
   ```bash
   pingr
   ```

## Deploy the Server on Render (Always Running)

Render's free Web Service tier supports WebSockets over HTTPS (`wss://`), which `PingrWSServer` uses by default (and responds `200 OK` on `GET /` for Render health checks).

1. Push this repo to GitHub.
2. On Render, create a **New Web Service** (or **Blueprint** using `render.yaml`):
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `PYTHONPATH=src python -m pingr.server --host 0.0.0.0`
3. Once deployed, note your Render URL (e.g. `https://pingr-server.onrender.com`), so the WebSocket URL is `wss://pingr-server.onrender.com`.
4. Test connecting locally with:
   ```bash
   pingr --url wss://pingr-server.onrender.com
   ```

## Publish to PyPI

1. Update `DEFAULT_SERVER_URL` in `src/pingr/client.py` to your Render `wss://...` URL so users only have to type `pingr`.
2. Build and upload:
   ```bash
   python -m build
   python -m twine upload dist/*
   ```
   *(Note: if `pingr` is already taken on PyPI, choose a unique `name` in `pyproject.toml`.)*

## Run Tests

```bash
python -m unittest -v test_server_client.py
```
