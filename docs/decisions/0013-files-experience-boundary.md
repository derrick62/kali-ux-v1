# ADR 0013 — Kali UX Files experience boundary

**Status:** Accepted for design
**Date:** 2026-12-27

## Context

Kali UX needs a Windows 11-inspired file-browsing experience with tabs, an icon-driven command bar, interactive breadcrumbs, Home, contextual details/preview and compact context menus. XFCE already provides a mature native file manager and Linux desktop services that should not be unnecessarily duplicated.

## Decision

Build Kali UX Files as an on-demand GTK3 application that owns navigation presentation, while delegating filesystem integration and ordinary file operations to GIO/GVfs and existing desktop services.

The application provides an explicit native file-manager fallback for unsupported or user-delegated workflows. It will not replace Thunar, become a daemon, take ownership of mounts or permissions, or implement a competing window manager.

The first implementation prioritizes the requested interaction model over feature breadth. Advanced search, archive management, remote administration and custom permission editing remain outside the initial scope.

## Rationale

This boundary provides the requested tab and visual experience while preserving mature Linux behavior for permissions, Trash, volumes, MIME associations and non-local locations. It matches Kali UX's existing principles: reuse native capabilities, keep features modular and fail safely.

## Consequences

Positive:

- Kali UX controls the distinctive interaction model.
- File operations benefit from established GIO/GVfs behavior.
- The feature remains a normal user application with no privileged helper.
- Unsupported workflows have a clear fallback.
- The Control Center remains a configuration surface rather than a file manager.

Costs and constraints:

- The application must maintain a real tab/navigation state model.
- GTK3 presentation work is required for the requested modern layout.
- Native fallback behavior must be tested and documented.
- Some Windows-like behavior will differ because Linux permissions, mounts and desktop integration are different.
