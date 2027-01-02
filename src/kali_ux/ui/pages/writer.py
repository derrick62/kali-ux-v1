"""GTK3 Control Center page for Kali UX Writer."""

from __future__ import annotations

from kali_ux.features.writer.integration import (
    discover_advanced_editor,
    is_kali_ux_writer_default,
)
from kali_ux.features.writer.spellcheck import SpellCheckService


def writer(app):
    page = app._page(
        "Writer",
        "writer",
        icon_name="x-office-document-symbolic",
        subtitle="Focused native GTK3 document editor that works standalone and coexists cleanly with LibreOffice.",
    )

    # 1. Feature toggle & launch
    main_group = app._group(page, "Kali UX Writer")
    writer_feature = app.model.get_feature("writer")

    writer_sw = app.Gtk.Switch()
    writer_sw.set_active(bool(writer_feature["enabled"]))
    writer_sw.set_sensitive(bool(writer_feature["available"] or writer_feature["enabled"]))
    writer_sw.connect("notify::active", app._on_feature_switch, "writer")
    app._row(
        main_group,
        "Enable Kali UX Writer",
        "Mark Kali UX Writer as active in your Kali UX feature preferences",
        writer_sw,
    )

    launch_btn = app.Gtk.Button(label="Open Kali UX Writer")
    launch_btn.connect("clicked", lambda *_: app.launch_writer())
    app._row(
        main_group,
        "Launch application",
        "Open Kali UX Writer as a standalone window (managed by xfwm4 and Snap Assist)",
        launch_btn,
    )

    # 2. Explicit, reversible XDG file associations
    integ_group = app._group(page, "Desktop Integration (Opt-in & Reversible)")

    is_default = is_kali_ux_writer_default()
    app.writer_assoc_pill = app._status_pill(
        "Kali UX Writer" if is_default else "System default", is_default
    )
    assoc_sw = app.Gtk.Switch()
    assoc_sw.set_active(is_default)
    assoc_sw.connect("notify::active", lambda w, _p: app.toggle_writer_associations(w))
    app.writer_assoc_switch = assoc_sw
    assoc_ctrl = app.Gtk.Box(spacing=10)
    assoc_ctrl.pack_start(app.writer_assoc_pill, False, False, 0)
    assoc_ctrl.pack_start(assoc_sw, False, False, 0)
    app._row(
        integ_group,
        "Default document editor",
        "Associate .odt, .docx, .rtf, and .md files with Kali UX Writer (toggle off to revert)",
        assoc_ctrl,
    )

    # 3. Coexistence & capabilities summary (read-only)
    coexist_group = app._group(page, "LibreOffice Coexistence & Capabilities")
    adv = discover_advanced_editor()
    adv_label = adv.display_name if adv is not None else "Not installed (optional)"
    app._row(
        coexist_group,
        "Advanced editor handoff",
        "Used for explicit 'Open in Advanced Editor' actions without altering LibreOffice defaults",
        app._status_pill(adv_label, adv is not None),
    )
    spell_status = SpellCheckService().status()
    spell_label = (
        f"{spell_status.backend} ({spell_status.language})"
        if spell_status.available
        else "No dictionary installed"
    )
    app._row(
        coexist_group,
        "Spell checking",
        "Uses local system dictionaries (aspell/hunspell) when available",
        app._status_pill(spell_label, spell_status.available),
    )
