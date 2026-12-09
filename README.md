# Pingr — Terminal Multi-Client Chat
```python
pip install pingg
```

A PyPI-packaged terminal broadcast chat (`pip install pingg` / `pingr`) with:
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


