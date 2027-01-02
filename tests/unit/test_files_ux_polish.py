"""Unit tests for Files UX polish: post-op selection, delete neighbor, inline new folder,
operation queue, enhanced type-ahead, recursive subfolder search, and Redo (Ctrl+Y).
"""

from __future__ import annotations

from pathlib import Path

from kali_ux.features.files.controller import FilesShellController
from kali_ux.features.files.gio_backend import (
    SearchCancelToken,
    search_directory_recursive,
)
from kali_ux.features.files.home import HomeDataProvider, HomeSnapshot
from kali_ux.features.files.model import (
    FileItem,
    FilesWindowModel,
    Location,
    find_type_ahead_index,
)
from kali_ux.features.files.operations import (
    FakeFileOperationsBackend,
    OperationProgress,
    OperationStatus,
    compute_action_availability,
    unique_new_folder_name,
)


class _EmptyHome(HomeDataProvider):
    def load_snapshot(self) -> HomeSnapshot:
        return HomeSnapshot()


def _make_controller(dirs: dict[str, list[FileItem]], start_uri: str) -> FilesShellController:
    backend = FakeFileOperationsBackend(directories=dirs)
    model = FilesWindowModel()
    model.active_tab.navigate(Location.from_uri(start_uri))
    return FilesShellController(
        model=model,
        home_provider=_EmptyHome(),
        directory_loader=lambda uri, _hidden: backend.list_directory(uri),
        ops_backend=backend,
    )


def test_post_operation_selection_for_create_rename_and_paste() -> None:
    root = Location.from_path("/work")
    other = Location.from_path("/dest")
    f1 = FileItem(uri=Location.from_path("/work/a.txt").uri, name="a.txt", is_dir=False)
    f2 = FileItem(uri=Location.from_path("/work/b.txt").uri, name="b.txt", is_dir=False)
    ctrl = _make_controller({root.uri: [f1, f2], other.uri: []}, root.uri)

    # Create folder selects the newly created folder and sets pending_focus_uri
    res = ctrl.create_folder("NewDir")
    assert res.status == OperationStatus.COMPLETED
    assert ctrl.model.active_tab.selection == list(res.affected_uris)
    assert ctrl.model.active_tab.pending_focus_uri == res.affected_uris[0]

    # Rename selects the renamed item
    res_ren = ctrl.rename_selected("RenamedDir")
    assert res_ren.status == OperationStatus.COMPLETED
    assert ctrl.model.active_tab.selection == list(res_ren.affected_uris)
    assert ctrl.model.active_tab.pending_focus_uri == res_ren.affected_uris[0]

    # Copy two files and paste into /dest -> both pasted files are selected, focus on first
    ctrl.model.active_tab.set_selection([f1.uri, f2.uri])
    assert ctrl.copy_selected() is True
    ctrl.navigate_to(other)
    res_paste = ctrl.paste()
    assert res_paste.status == OperationStatus.COMPLETED
    assert len(res_paste.affected_uris) == 2
    assert ctrl.model.active_tab.selection == list(res_paste.affected_uris)
    assert ctrl.model.active_tab.pending_focus_uri == res_paste.affected_uris[0]


def test_trash_selects_neighboring_item() -> None:
    root = Location.from_path("/work")
    items = [
        FileItem(uri=Location.from_path(f"/work/{n}").uri, name=n, is_dir=False)
        for n in ("alpha.txt", "beta.txt", "gamma.txt")
    ]
    ctrl = _make_controller({root.uri: list(items)}, root.uri)

    # Deleting middle item ("beta.txt") selects next item ("gamma.txt")
    ctrl.model.active_tab.set_selection([items[1].uri])
    res = ctrl.trash_selected()
    assert res.status == OperationStatus.COMPLETED
    assert ctrl.model.active_tab.selection == [items[2].uri]
    assert ctrl.model.active_tab.pending_focus_uri == items[2].uri

    # Deleting last remaining item ("gamma.txt") falls back to previous item ("alpha.txt")
    res2 = ctrl.trash_selected()
    assert res2.status == OperationStatus.COMPLETED
    assert ctrl.model.active_tab.selection == [items[0].uri]


def test_unique_new_folder_name_sequence() -> None:
    assert unique_new_folder_name(set()) == "New folder"
    assert unique_new_folder_name({"New folder"}) == "New folder (2)"
    assert unique_new_folder_name({"New folder", "New folder (2)"}) == "New folder (3)"


def test_operation_queue_does_not_block_unrelated_actions() -> None:
    root = Location.from_path("/work")
    f1 = FileItem(uri=Location.from_path("/work/a.txt").uri, name="a.txt", is_dir=False)
    ctrl = _make_controller({root.uri: [f1]}, root.uri)
    ctrl.model.active_tab.set_selection([f1.uri])
    ctrl.copy_selected()

    # Simulate an active copy job in the queue
    job1 = ctrl._start_operation_job(
        OperationProgress(operation="copy", current_index=1, total_items=5, current_name="big.iso")
    )
    job2 = ctrl._start_operation_job(
        OperationProgress(operation="compress", current_index=0, total_items=2, current_name="a.zip")
    )
    assert len(ctrl.active_operation_list()) == 2
    assert ctrl.active_progress is not None
    assert ctrl.active_progress.job_id == job1

    # While copy & compress run, user can still paste, create folder, rename, copy, cut, trash
    avail = ctrl.action_availability()
    assert avail.can_paste is True
    assert avail.can_create_folder is True
    assert avail.can_rename is True
    assert avail.can_copy is True
    assert avail.can_trash is True

    # Explicit busy=True still disables everything for backward compatibility
    assert compute_action_availability(ctrl.model.active_tab, ctrl.clipboard, busy=True).can_paste is False

    # Finishing jobs clears queue cleanly
    ctrl._finish_operation_job(job1)
    assert len(ctrl.active_operation_list()) == 1
    assert ctrl.active_progress.job_id == job2
    ctrl._finish_operation_job(job2)
    assert ctrl.active_progress is None


def test_type_ahead_supports_spaces_and_repeated_letter_cycling() -> None:
    items = [
        FileItem(uri="file:///d/alpha.txt", name="alpha.txt", is_dir=False),
        FileItem(uri="file:///d/apricot.txt", name="apricot.txt", is_dir=False),
        FileItem(uri="file:///d/avocado.txt", name="avocado.txt", is_dir=False),
        FileItem(uri="file:///d/My Doc.txt", name="My Doc.txt", is_dir=False),
        FileItem(uri="file:///d/My Notes.txt", name="My Notes.txt", is_dir=False),
    ]
    # Spaces inside prefix are preserved
    assert find_type_ahead_index(items, "my n") == 4
    assert find_type_ahead_index(items, "my d") == 3

    # Repeated single letter cycles from current index and wraps around
    assert find_type_ahead_index(items, "a", start_index=0, cycle=True) == 1
    assert find_type_ahead_index(items, "a", start_index=1, cycle=True) == 2
    assert find_type_ahead_index(items, "a", start_index=2, cycle=True) == 0


def test_recursive_subfolder_search_and_cancellation(tmp_path: Path) -> None:
    (tmp_path / "top_report.txt").write_text("hi", encoding="utf-8")
    sub = tmp_path / "nested" / "deep"
    sub.mkdir(parents=True)
    deep_file = sub / "deep_report.txt"
    deep_file.write_text("deep", encoding="utf-8")
    hidden_dir = tmp_path / ".secret"
    hidden_dir.mkdir()
    (hidden_dir / "hidden_report.txt").write_text("secret", encoding="utf-8")

    root_uri = Location.from_path(tmp_path).uri
    found = search_directory_recursive(root_uri, "report", show_hidden=False)
    names = {item.name for item in found}
    assert names == {"top_report.txt", "deep_report.txt"}

    found_hidden = search_directory_recursive(root_uri, "report", show_hidden=True)
    assert "hidden_report.txt" in {item.name for item in found_hidden}

    # Pre-cancelled token returns immediately with no matches
    token = SearchCancelToken()
    token.cancel()
    assert search_directory_recursive(root_uri, "report", cancel_token=token) == []

    # Controller integrates recursive search loader and cancels when cleared
    cancelled_tokens: list[SearchCancelToken] = []

    def _fake_search_async(uri: str, query: str, *, show_hidden: bool = False, on_batch):
        tok = SearchCancelToken()
        cancelled_tokens.append(tok)
        on_batch(search_directory_recursive(uri, query, show_hidden=show_hidden), True)
        return tok

    model = FilesWindowModel()
    model.active_tab.navigate(Location.from_path(tmp_path))
    ctrl = FilesShellController(
        model=model,
        home_provider=_EmptyHome(),
        recursive_search_loader=_fake_search_async,
    )
    ctrl.set_search_query("deep_report")
    assert [i.name for i in ctrl.model.active_tab.visible_items()] == ["deep_report.txt"]
    assert ctrl.model.active_tab.search_in_progress is False

    ctrl.clear_search()
    assert cancelled_tokens[-1].is_cancelled() is True
    assert ctrl.model.active_tab.search_results is None


def test_redo_restores_undone_rename_and_move_and_clears_on_new_mutation() -> None:
    root = Location.from_path("/work")
    dest = Location.from_path("/dest")
    f1 = FileItem(uri=Location.from_path("/work/orig.txt").uri, name="orig.txt", is_dir=False)
    ctrl = _make_controller({root.uri: [f1], dest.uri: []}, root.uri)

    # Rename -> Undo -> Redo
    ctrl.model.active_tab.set_selection([f1.uri])
    res_ren = ctrl.rename_selected("renamed.txt")
    assert res_ren.status == OperationStatus.COMPLETED
    assert ctrl.can_undo is True
    assert ctrl.can_redo is False

    res_undo = ctrl.undo_last()
    assert res_undo.status == OperationStatus.COMPLETED
    assert [i.name for i in ctrl.model.active_tab.items] == ["orig.txt"]
    assert ctrl.can_redo is True

    res_redo = ctrl.redo_last()
    assert res_redo.status == OperationStatus.COMPLETED
    assert [i.name for i in ctrl.model.active_tab.items] == ["renamed.txt"]
    assert ctrl.can_undo is True
    assert ctrl.can_redo is False

    # Move -> Undo -> Redo
    renamed_uri = ctrl.model.active_tab.items[0].uri
    ctrl.model.active_tab.set_selection([renamed_uri])
    ctrl.cut_selected()
    ctrl.navigate_to(dest)
    assert ctrl.paste().status == OperationStatus.COMPLETED
    assert [i.name for i in ctrl.model.active_tab.items] == ["renamed.txt"]

    assert ctrl.undo_last().status == OperationStatus.COMPLETED
    assert ctrl.can_redo is True
    assert ctrl.redo_last().status == OperationStatus.COMPLETED
    assert [i.name for i in ctrl.model.active_tab.items] == ["renamed.txt"]

    # New mutation clears redo stack
    assert ctrl.undo_last().status == OperationStatus.COMPLETED
    assert ctrl.can_redo is True
    ctrl.navigate_to(root)
    ctrl.model.active_tab.set_selection([ctrl.model.active_tab.items[0].uri])
    assert ctrl.rename_selected("fresh.txt").status == OperationStatus.COMPLETED
    assert ctrl.can_redo is False
