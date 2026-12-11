# ADR 0011 — Gesture Input Provider and Coexistence Strategy

**Status:** Accepted for Milestone 2  
**Date:** 2026-12-11

## Context

SwipeSwitch currently reads touchpad multi-finger gestures from `libinput debug-events`. While effective for prototyping, `libinput debug-events` is a diagnostic CLI tool that requires read access to `/dev/input/event*` and can conflict with other user-session gesture daemons (`fusuma`, `libinput-gestures`, `touchegg`).

## Decision

1. **Unprivileged Ownership Only:** Kali UX will never elevate privileges (`sudo`/`pkexec`) or silently modify `/dev/input/*` permissions or group memberships.
2. **Explicit Onboarding & Diagnostics:** When `input_access` is missing, Diagnostics and the Control Center onboarding view surface the exact user-actionable remediation (e.g. adding the user to the `input` group and re-logging in) without running it automatically.
3. **Coexistence Over Hijacking:** `GestureInputService` remains the single listener owner inside Kali UX. External gesture daemons are detected read-only and reported as conflicts, never stopped or disabled.
4. **Provider Abstraction:** Keep `libinput debug-events` behind the `GestureInputService` listener boundary so an XInput2 / `libinput` C-extension provider can be swapped in later without changing `GestureRecognizer`, `GestureActionRouter`, or feature controllers.
