from pathlib import Path

from vera.setup_strata import PACK_FILES, installer_name, launch_command, pending_files, strata_candidates


def test_each_system_has_its_own_installer():
    assert installer_name("darwin") == "install.sh"
    assert installer_name("win32") == "install.ps1"


def test_the_launch_uses_inkling_on_mac_and_qwen4_on_windows():
    command = launch_command(Path("strata"), platform="darwin")
    assert command[1:6] == ["launch", "--family", "inkling-2-mini", "--model", "SQ-10"]
    assert "--vision" in command and command[command.index("--vision") + 1] == "off"
    assert "--thinking" in command and command[command.index("--thinking") + 1] == "off"
    assert command[command.index("--context") + 1] == "8192"
    assert "STRATA_METAL_STREAM=1" not in command
    assert "--plan" not in command
    planned = launch_command(Path("strata"), plan=True, platform="darwin")
    assert planned[-1] == "--plan"
    pack = Path("C:/models/Qwen4-35B-A3B-Compact-abliterated.strata")
    windows = launch_command(Path("strata.cmd"), platform="win32", model_path=pack)
    assert windows[1:6] == ["launch", "--family", "qwen4-35b-a3b", "--model-path", str(pack)]
    assert windows[windows.index("--custom-label") + 1] == "qwen4-abliterated"
    assert windows[windows.index("--context") + 1] == "16384"
    assert windows[windows.index("--ple") + 1] == "q8"
    assert windows[windows.index("--mtp") + 1] == "on"


def test_a_finished_download_is_not_fetched_again(tmp_path):
    ready = tmp_path / "note.txt"
    ready.write_text("ok")
    assert pending_files(tmp_path, (("note.txt", 2),)) == []
    assert pending_files(tmp_path, (("note.txt", 3),)) == [("note.txt", 3)]
    assert PACK_FILES[0][0] == "Qwen4-35B-A3B-Compact-abliterated.strata"


def test_the_command_is_looked_up_in_the_user_folder():
    home = Path("/Users/vera")
    mac = strata_candidates("darwin", home)
    assert mac[0] == home / ".local" / "bin" / "strata"
    windows = strata_candidates("win32", Path("C:/Users/vera"), r"C:\Users\vera\AppData\Local")
    assert windows[0].name == "strata.cmd"
