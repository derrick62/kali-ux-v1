"""Redesigned Start Screen and Document Recovery views for Kali UX Writer."""

from __future__ import annotations

import datetime

from kali_ux.features.writer.templates import BUILT_IN_TEMPLATES

_TEMPLATE_PREVIEWS: dict[str, tuple[str, str]] = {
    "blank": ("", "Clean blank canvas"),
    "meeting_notes": ("Meeting Notes\n• Agenda\n1. Action item", "Structured notes"),
    "short_report": ("Report Title\nExecutive Summary\n• Key finding", "Structured report"),
    "letter": ("Date\nDear Recipient,\nSincerely,", "Formal letter"),
}


def build_start_screen(app):
    """Build the redesigned, visually structured Start Screen."""
    Gtk = app.Gtk
    scroller = Gtk.ScrolledWindow()
    scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroller.get_style_context().add_class("kali-writer-start-bg")

    shell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    shell.get_style_context().add_class("kali-writer-start-shell")
    shell.set_halign(Gtk.Align.CENTER)
    shell.set_size_request(860, -1)

    # Top brand + primary open/return bar
    header_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
    brand_icon = Gtk.Image.new_from_icon_name("x-office-document", Gtk.IconSize.DIALOG)
    brand_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    title = Gtk.Label(label="Kali UX Writer", xalign=0.0)
    title.get_style_context().add_class("kali-writer-brand-title")
    subtitle = Gtk.Label(
        label="Calm, native writing for everyday documents — standalone and LibreOffice-friendly.",
        xalign=0.0,
    )
    subtitle.get_style_context().add_class("kali-writer-brand-subtitle")
    brand_text.pack_start(title, False, False, 0)
    brand_text.pack_start(subtitle, False, False, 0)

    header_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    header_actions.set_valign(Gtk.Align.CENTER)
    open_btn = Gtk.Button()
    open_btn.get_style_context().add_class("kali-writer-primary-btn")
    open_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    open_box.pack_start(
        Gtk.Image.new_from_icon_name("document-open-symbolic", Gtk.IconSize.MENU), False, False, 0
    )
    open_box.pack_start(Gtk.Label(label="Open Document…"), False, False, 0)
    open_btn.add(open_box)
    open_btn.connect("clicked", lambda _w: app.action_open())

    back_btn = Gtk.Button(label="Return to Editor")
    back_btn.get_style_context().add_class("kali-writer-primary-btn")
    back_btn.connect("clicked", lambda _w: app._show_editor_view())

    header_actions.pack_start(open_btn, False, False, 0)
    header_actions.pack_start(back_btn, False, False, 0)

    header_row.pack_start(brand_icon, False, False, 0)
    header_row.pack_start(brand_text, True, True, 0)
    header_row.pack_end(header_actions, False, False, 0)
    shell.pack_start(header_row, False, False, 4)

    # Inline recovery alert banner (hidden when no recovery snapshots exist)
    app._start_recovery_banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    app._start_recovery_banner.get_style_context().add_class("kali-writer-recovery-banner")
    app._start_recovery_banner.set_no_show_all(True)
    app._start_recovery_label = Gtk.Label(xalign=0.0)
    rec_open_btn = Gtk.Button(label="Review & Recover")
    rec_open_btn.get_style_context().add_class("suggested-action")
    rec_open_btn.connect("clicked", lambda _w: app._show_recovery_view())
    app._start_recovery_banner.pack_start(
        Gtk.Image.new_from_icon_name("document-revert-symbolic", Gtk.IconSize.MENU),
        False,
        False,
        0,
    )
    app._start_recovery_banner.pack_start(app._start_recovery_label, True, True, 0)
    app._start_recovery_banner.pack_end(rec_open_btn, False, False, 0)
    shell.pack_start(app._start_recovery_banner, False, False, 4)

    # "Start a new document" visual template cards
    new_heading = Gtk.Label(label="Start a new document", xalign=0.0)
    new_heading.get_style_context().add_class("kali-writer-section-heading")
    shell.pack_start(new_heading, False, False, 0)

    cards_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
    for tpl in BUILT_IN_TEMPLATES:
        card = Gtk.Button()
        card.get_style_context().add_class("kali-writer-template-card")
        card.set_tooltip_text(tpl.description)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        preview = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        preview.get_style_context().add_class("kali-writer-template-preview")
        sketch, _tag = _TEMPLATE_PREVIEWS.get(tpl.key, ("", ""))
        if tpl.key == "blank":
            plus = Gtk.Image.new_from_icon_name("document-new-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
            plus.set_valign(Gtk.Align.CENTER)
            plus.set_halign(Gtk.Align.CENTER)
            preview.pack_start(plus, True, True, 8)
        else:
            p_lbl = Gtk.Label(label=sketch, xalign=0.0, yalign=0.0)
            p_lbl.set_opacity(0.62)
            preview.pack_start(p_lbl, True, True, 0)

        t_lbl = Gtk.Label(label=tpl.title, xalign=0.0)
        t_lbl.get_style_context().add_class("kali-writer-template-title")
        d_lbl = Gtk.Label(label=tpl.description, xalign=0.0)
        d_lbl.set_line_wrap(True)
        d_lbl.set_max_width_chars(22)
        d_lbl.get_style_context().add_class("kali-writer-template-desc")

        vbox.pack_start(preview, False, False, 0)
        vbox.pack_start(t_lbl, False, False, 0)
        vbox.pack_start(d_lbl, False, False, 0)
        card.add(vbox)

        if tpl.key == "blank":
            card.connect("clicked", lambda _w: app.action_new())
        else:
            card.connect("clicked", lambda _w, key=tpl.key: app.action_new_from_template(key))
        cards_row.pack_start(card, True, True, 0)

    shell.pack_start(cards_row, False, False, 0)

    # Recent documents section
    rec_heading = Gtk.Label(label="Recent documents", xalign=0.0)
    rec_heading.get_style_context().add_class("kali-writer-section-heading")
    shell.pack_start(rec_heading, False, False, 0)

    app._start_recent_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    shell.pack_start(app._start_recent_box, False, False, 0)

    scroller.add(shell)
    return scroller


def rebuild_start_screen_data(app) -> None:
    """Refresh recent-document rows and recovery banner on the Start Screen."""
    Gtk = app.Gtk
    recoverable = app.controller.list_recoverable()
    if getattr(app, "_start_recovery_banner", None) is not None:
        if recoverable:
            count = len(recoverable)
            noun = "document" if count == 1 else "documents"
            app._start_recovery_label.set_text(
                f"{count} unsaved {noun} from an interrupted session can be recovered."
            )
            app._start_recovery_banner.show_all()
        else:
            app._start_recovery_banner.hide()

    box = getattr(app, "_start_recent_box", None)
    if box is None:
        return
    for child in list(box.get_children()):
        box.remove(child)

    recents = app.controller.list_recent(limit=8, existing_only=True)
    if not recents:
        empty = Gtk.Label(
            label="No recent documents yet. Pick a template above or open an existing .docx, .odt, .html, .rtf, .md, or .txt file.",
            xalign=0.0,
        )
        empty.get_style_context().add_class("kali-writer-brand-subtitle")
        empty.set_line_wrap(True)
        box.pack_start(empty, False, False, 6)
    else:
        for item in recents:
            btn = Gtk.Button()
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.get_style_context().add_class("kali-writer-recent-row")
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)

            ext = (item.path.suffix.lstrip(".") or "DOC").upper()
            pill = Gtk.Label(label=ext)
            pill.get_style_context().add_class("kali-writer-ext-pill")

            text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            t_lbl = Gtk.Label(label=item.title, xalign=0.0)
            t_lbl.get_style_context().add_class("kali-writer-template-title")
            p_lbl = Gtk.Label(label=str(item.path.parent), xalign=0.0)
            p_lbl.get_style_context().add_class("kali-writer-template-desc")
            text_col.pack_start(t_lbl, False, False, 0)
            text_col.pack_start(p_lbl, False, False, 0)

            row.pack_start(pill, False, False, 0)
            row.pack_start(text_col, True, True, 0)
            btn.add(row)
            btn.connect("clicked", lambda _w, p=item.path: app._open_specific_path(p))
            box.pack_start(btn, False, False, 0)
    box.show_all()


def build_recovery_screen(app):
    """Build the polished Document Recovery view."""
    Gtk = app.Gtk
    scroller = Gtk.ScrolledWindow()
    scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroller.get_style_context().add_class("kali-writer-start-bg")

    shell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    shell.get_style_context().add_class("kali-writer-start-shell")
    shell.set_halign(Gtk.Align.CENTER)
    shell.set_size_request(780, -1)

    title = Gtk.Label(label="Document Recovery", xalign=0.0)
    title.get_style_context().add_class("kali-writer-brand-title")
    subtitle = Gtk.Label(
        label="Kali UX Writer preserved these unsaved snapshots from an interrupted session.",
        xalign=0.0,
    )
    subtitle.get_style_context().add_class("kali-writer-brand-subtitle")
    shell.pack_start(title, False, False, 0)
    shell.pack_start(subtitle, False, False, 0)

    app._recovery_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    shell.pack_start(app._recovery_list_box, False, False, 8)

    nav_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    start_btn = Gtk.Button(label="Continue to Start Screen")
    start_btn.connect("clicked", lambda _w: app._show_start_view())
    nav_row.pack_start(start_btn, False, False, 0)
    shell.pack_start(nav_row, False, False, 8)

    scroller.add(shell)
    return scroller


def rebuild_recovery_screen(app) -> None:
    """Populate the Recovery screen with timestamped snapshot cards."""
    Gtk = app.Gtk
    box = getattr(app, "_recovery_list_box", None)
    if box is None:
        return
    for child in list(box.get_children()):
        box.remove(child)
    entries = app.controller.list_recoverable()
    if not entries:
        lbl = Gtk.Label(label="No pending recovery snapshots.", xalign=0.0)
        lbl.get_style_context().add_class("kali-writer-brand-subtitle")
        box.pack_start(lbl, False, False, 4)
    else:
        for entry in entries:
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            card.get_style_context().add_class("kali-writer-stat-card")

            ts = datetime.datetime.fromtimestamp(entry.saved_at).strftime("%Y-%m-%d %H:%M")
            orig = str(entry.original_path) if entry.original_path else "Untitled document"
            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t_lbl = Gtk.Label(label=entry.title, xalign=0.0)
            t_lbl.get_style_context().add_class("kali-writer-template-title")
            sub = Gtk.Label(label=f"{orig}  •  Saved {ts}", xalign=0.0)
            sub.get_style_context().add_class("kali-writer-template-desc")
            info.pack_start(t_lbl, False, False, 0)
            info.pack_start(sub, False, False, 0)

            rec_btn = Gtk.Button(label="Recover")
            rec_btn.get_style_context().add_class("suggested-action")
            rec_btn.connect("clicked", lambda _w, rid=entry.recovery_id: app._recover_entry(rid))
            disc_btn = Gtk.Button(label="Discard")
            disc_btn.connect("clicked", lambda _w, rid=entry.recovery_id: app._discard_entry(rid))

            card.pack_start(info, True, True, 0)
            card.pack_end(disc_btn, False, False, 0)
            card.pack_end(rec_btn, False, False, 0)
            box.pack_start(card, False, False, 0)
    box.show_all()
