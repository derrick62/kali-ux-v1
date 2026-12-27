# Kali UX — Development Guide

## Development approach

Kali UX focuses on a cohesive, maintainable set of XFCE/X11 desktop features: **SwipeSwitch**, **Task View**, **Window Peek**, **Snap Assist**, and **Kali UX Files**, managed by the **Control Center** and read-only **Diagnostics**.

For each change:
- Identify the user-visible behavior and acceptance criteria.
- Trace the responsible feature, shared service, and platform adapter.
- Keep GTK presentation separate from pure domain logic and backends.
- Prefer the shared `WindowService` / `X11WindowManager` for `wmctrl`/`xprop` operations and GIO/GVfs for filesystem operations.
- Preserve `xfwm4`, Thunar, and XFCE as authoritative system components.
- Add automated tests for logic and failure cases.
- Run the full test suite and bytecode check.
- Perform target-desktop testing for GTK, X11, GIO, input, and window behavior.
- Update documentation, status, and changelog.

## Prerequisites

- Python 3.10 or newer.
- GTK3/PyGObject/GIO/libwnck system bindings (`python3-gi`, `gir1.2-gtk-3.0`, `gir1.2-gdkpixbuf-2.0`, `gir1.2-wnck-3.0`).
- X11 utilities (`wmctrl`, `x11-utils`, `xfconf`).
- `libinput-tools` for SwipeSwitch input.
- `pytest` (and optionally `ruff`) for development.

Install GI bindings through APT and create the virtual environment with `--system-site-packages`. Do not use `sudo pip` or modify Kali's system Python.

## Setup

```bash
git clone https://github.com/derrick62/kali-ux-v1.git
cd kali-ux-v1
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python3 -m pip install --no-deps -e '.[dev]'
```

## Useful commands

```bash
./scripts/check.sh
python3 -m compileall -q src tests
PYTHONPATH=src python3 -m pytest -q
./scripts/build-deb.sh
kali-ux --version
kali-ux status
kali-ux features
kali-ux gui
kali-ux files
kali-ux swipeswitch --check
kali-ux swipeswitch --debug
```

## Repository conventions

- Use the `src/` layout.
- Keep tests under `tests/`, mirroring package responsibilities.
- Keep GTK widgets in UI/page/view modules and domain logic in feature models/services.
- Keep platform-specific behavior behind `platform/` and GIO adapters.
- Use dependency injection for command runners and desktop backends where it improves tests.
- Avoid circular imports, global mutable state, and feature-to-feature private imports.
- Use argument arrays, bounded subprocess timeouts, and explicit child-process shutdown.
- Keep logs and diagnostics privacy-safe.

## Git workflow

Use focused branches and commits. Before committing, run tests and bytecode checks, inspect the diff, ensure no local paths, secrets, or generated build artifacts (`.pybuild/`, `build/`) are included, and update docs and changelog.

## Desktop safety

- Test in a normal user XFCE/X11 session.
- Do not run GTK as root.
- Do not change device permissions, default apps, or stop another gesture daemon automatically.
- Verify recovery behavior after Show Desktop operations, Snap Assist moves, and cancelled Kali UX Files transfers.
- Keep `Super+E` resilient so Thunar always opens if Kali UX Files is unavailable or not selected as default.
