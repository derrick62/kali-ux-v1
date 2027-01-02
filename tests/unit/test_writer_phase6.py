"""Phase 6 unit tests for Kali UX Writer desktop integration, associations, and packaging."""

from __future__ import annotations

import json
from pathlib import Path

from kali_ux.cli import main
from kali_ux.features.writer import (
    WRITER_DESKTOP_ID,
    WRITER_DOCUMENT_MIMES,
    FormatRegistry,
    create_new_writer_document_in_dir,
    discover_advanced_editor,
    is_kali_ux_writer_default,
    launch_writer_detached,
    open_in_advanced_editor,
    set_writer_file_associations,
)
from kali_ux.platform.commands import CommandResult


def test_reversible_xdg_file_associations_record_and_restore_previous_defaults():
    state = {
        "application/vnd.oasis.opendocument.text": "libreoffice-writer.desktop",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "libreoffice-writer.desktop",
        "application/rtf": "libreoffice-writer.desktop",
        "text/markdown": "mousepad.desktop",
    }

    def fake_runner(argv):
        if argv[:3] == ["xdg-mime", "query", "default"]:
            return CommandResult(True, 0, state.get(argv[3], "") + "\n")
        if argv[:2] == ["xdg-mime", "default"]:
            state[argv[3]] = argv[2]
            return CommandResult(True, 0, "")
        return CommandResult(False, 1, "", "unsupported")

    assert is_kali_ux_writer_default(runner=fake_runner) is False

    ok, msg, recorded = set_writer_file_associations(True, runner=fake_runner)
    assert ok is True
    assert "4" in msg
    assert recorded["text/markdown"] == "mousepad.desktop"
    assert is_kali_ux_writer_default(runner=fake_runner) is True
    assert all(state[m] == WRITER_DESKTOP_ID for m in WRITER_DOCUMENT_MIMES)

    # Revert restores exact previous handlers (including mousepad for markdown!)
    ok2, _msg2, _rec2 = set_writer_file_associations(
        False, previous_defaults=recorded, runner=fake_runner
    )
    assert ok2 is True
    assert is_kali_ux_writer_default(runner=fake_runner) is False
    assert state["text/markdown"] == "mousepad.desktop"
    assert state["application/vnd.oasis.opendocument.text"] == "libreoffice-writer.desktop"


def test_optional_advanced_editor_discovery_and_handoff(tmp_path):
    doc_path = tmp_path / "report.docx"
    doc_path.write_bytes(b"placeholder")

    # Absent LibreOffice degrades cleanly
    assert discover_advanced_editor(which=lambda _b: None) is None
    ok_missing, msg_missing = open_in_advanced_editor(doc_path, which=lambda _b: None)
    assert ok_missing is False
    assert "not installed" in msg_missing.lower()

    # Present lowriter launches detached
    launched: list[list[str]] = []

    def fake_popen(argv, **_kwargs):
        launched.append(list(argv))
        return object()

    adv = discover_advanced_editor(which=lambda b: "/usr/bin/lowriter" if b == "lowriter" else None)
    assert adv is not None and adv.display_name == "LibreOffice Writer"
    ok_found, msg_found = open_in_advanced_editor(
        doc_path,
        which=lambda b: "/usr/bin/lowriter" if b == "lowriter" else None,
        popen=fake_popen,
    )
    assert ok_found is True
    assert "LibreOffice Writer" in msg_found
    assert launched == [["/usr/bin/lowriter", str(doc_path.resolve())]]


def test_files_new_document_helper_and_detached_launch(tmp_path):
    p1 = create_new_writer_document_in_dir(tmp_path)
    p2 = create_new_writer_document_in_dir(tmp_path)
    assert p1.name == "New Document.odt"
    assert p2.name == "New Document 2.odt"
    assert p1.is_file() and p2.is_file()
    # Created files are valid ODT documents readable by Writer
    loaded = FormatRegistry().load(p1)
    assert loaded.document.metadata.title == "New Document"

    spawned: list[list[str]] = []
    ok, err = launch_writer_detached(
        p1,
        popen=lambda argv, **_kw: spawned.append(list(argv)) or object(),
    )
    assert ok is True and err is None
    assert spawned and "writer" in spawned[0] and str(p1) in spawned[0]


def test_desktop_entry_packaging_and_control_center_modules():
    root = Path(__file__).resolve().parents[2]
    desktop = root / "packaging" / "kali-ux-writer.desktop"
    install = root / "debian" / "kali-ux.install"
    assert desktop.is_file()
    text = desktop.read_text(encoding="utf-8")
    assert "Exec=kali-ux writer %U" in text
    assert "StartupWMClass=kali-ux-writer" in text
    assert "application/vnd.oasis.opendocument.text" in text
    assert "application/vnd.openxmlformats-officedocument.wordprocessingml.document" in text
    assert "packaging/kali-ux-writer.desktop usr/share/applications" in install.read_text(
        encoding="utf-8"
    )

    # Control Center modules import cleanly
    from kali_ux.ui.pages.writer import writer as build_writer_page
    from kali_ux.ui.writer_actions import WriterActionsMixin

    assert callable(build_writer_page)
    assert hasattr(WriterActionsMixin, "toggle_writer_associations")


def test_phase6_cli_check_reports_integration_phase(capsys):
    assert main(["writer", "--check"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["phase"] == "phase-6-integration"
    assert "advanced_editor" in payload
