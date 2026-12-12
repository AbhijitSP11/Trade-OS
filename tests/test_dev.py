import os

from tradeos.cli import ui_install_reason


def test_ui_install_reason(tmp_path):
    ui = tmp_path
    (ui / "package-lock.json").write_text("{}")
    assert ui_install_reason(ui) == "first run"
    (ui / "node_modules").mkdir()
    assert ui_install_reason(ui) == "Vite is missing"   # folder exists, vite doesn't
    (ui / "node_modules" / "vite").mkdir()
    (ui / "node_modules" / "vite" / "package.json").write_text("{}")
    installed = ui / "node_modules" / ".package-lock.json"
    installed.write_text("{}")
    os.utime(ui / "package-lock.json", (1, 1))
    assert ui_install_reason(ui) is None
    os.utime(ui / "package-lock.json", None)
    os.utime(installed, (1, 1))
    assert ui_install_reason(ui) == "package list changed"
