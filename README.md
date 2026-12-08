# umamusume-macro

An **archived CV-driven desktop UI state-machine study (Jul 2025)** originally built as an exploration of OpenCV template matching, non-maximum suppression (NMS), Tkinter overlay controls, and OS-level input automation on Windows (1920x1080).

> **Status:** Archived learning project (Jul 2025), cleaned up for public archival. Not actively maintained.

## Scope & Architecture

- **Screen-pixel + OS input automation only:** Reads screen regions via OpenCV (`cv2.matchTemplate`) with IoU-based NMS to detect UI states and dispatches mouse/keyboard input through PyAutoGUI and an AutoHotkey v2 helper (`macro_helper.ahk`). It does **not** perform memory reading, DLL injection, binary patching, or network/packet tampering.
- **No copyrighted assets distributed:** All Cygames / *Umamusume: Pretty Derby* screenshots and template PNGs have been removed from this repository. Users must supply their own local template captures under `images/` (see [`images/README.md`](images/README.md)).
- **Safe rule evaluation:** Scoring expressions in `rules.txt` are evaluated with a strict Python `ast.parse` allowlist (arithmetic, comparisons, boolean/ternary operators, and container subscripts only — no `eval()`, attribute access, or function calls).

## Layout

| Path | What |
|---|---|
| `macro.py` | Tkinter overlay GUI, state machine, OpenCV template matcher, NMS scorer, safe AST rule evaluator |
| `images/README.md` | Directory layout and naming guide for user-supplied local template PNGs |
| `rules.txt` | Per-card and global scoring rules (`SS=20, S=4, A=2, B=0.5`) |
| `macro_helper.ahk` | AutoHotkey v2 helper that executes screen-coordinate commands from `command.txt` |
| `config.example.txt` | Template configuration file; copy to `config.txt` for local webhook/resolution settings |
| `run.bat` | Relative-path launcher (`%~dp0macro.py`) |
| `requirements.txt` | Python dependencies imported by `macro.py` |

## Run (Windows)

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy config.example.txt config.txt
# Populate local templates under images/ per images/README.md
python macro.py
```

Or double-click `run.bat` (uses `.venv\Scripts\python.exe` if present, otherwise `python` on `PATH`).

## Disclaimer

This codebase is published strictly as an archival computer-vision and desktop UI automation study. Automating interactions with live games or online services may violate their Terms of Service; use this code only in compliance with applicable terms and local laws. `config.txt`, `logs/`, and `images/**/*.png` are gitignored to keep webhooks, logs, and local screenshots out of version control.
