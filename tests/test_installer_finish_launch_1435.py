"""Keep Finish launch routed through the desktop Explorer on an exported tree."""

from pathlib import Path
import re


INSTALLER = Path(__file__).resolve().parents[1] / "installer" / "samsara.iss"


def test_finish_checkbox_launches_only_when_checked_in_interactive_setup():
    script = INSTALLER.read_text(encoding="utf-8")
    finish_page = script.split("procedure CurPageChanged", 1)[1].split(
        "function NextButtonClick", 1
    )[0]
    finish_click = script.split("function NextButtonClick", 1)[1].split(
        "function InitializeUninstall", 1
    )[0]

    assert "if CurPageID = wpFinished then" in finish_page
    assert "{cm:LaunchProgram,{#AppName}}" in finish_page
    assert finish_page.index("if WizardSilent() or WizardForm.YesRadio.Visible then exit;") < (
        finish_page.index("LaunchSamsaraCheck := TNewCheckBox.Create")
    )
    assert "LaunchSamsaraCheck.Checked := True;" in finish_page
    assert "LaunchFromDesktopExplorer" not in finish_page
    assert re.search(
        r"if \(CurPageID <> wpFinished\) or WizardSilent\(\) then exit;\s+"
        r"if LaunchSamsaraCheck = nil then exit;\s+"
        r"if LaunchSamsaraCheck\.Checked then LaunchFromDesktopExplorer\(\);",
        finish_click,
    )
    assert not re.search(r"^\[Run\]\s*$", script, re.M | re.I)


def test_desktop_shell_gets_the_resolved_executable_and_working_directory():
    script = INSTALLER.read_text(encoding="utf-8")
    launch = script.split("procedure LaunchFromDesktopExplorer", 1)[1].split(
        "procedure CurPageChanged", 1
    )[0]

    assert "WindowClass: Cardinal;" in launch
    assert re.search(
        r"WindowClass := 8;[^\n]*\n\s*DesktopClass := WindowClass;", launch
    )
    assert "Windows := Shell.Windows();" in launch
    assert "Desktop := Windows.Item(DesktopClass);" in launch
    assert "DesktopShell := Desktop.Document.Application;" in launch
    assert re.search(
        r"DesktopShell\.ShellExecute\(ExpandConstant\('\{app\}\\\{#AppExeName\}'\), '',\s+"
        r"ExpandConstant\('\{app\}'\), 'open', SW_SHOWNORMAL\);",
        launch,
    )


def test_missing_desktop_reports_manual_launch_and_keeps_setup_successful():
    script = INSTALLER.read_text(encoding="utf-8")
    launch = script.split("procedure LaunchFromDesktopExplorer", 1)[1].split(
        "procedure CurPageChanged", 1
    )[0]
    attempt, fallback = launch.split("  except\n", 1)
    assert attempt.index("if GetShellWindow() = 0 then") < attempt.index("CreateOleObject")
    assert "Open it from the Windows Start menu" in fallback
    assert "Samsara.exe in the installation folder" in fallback
    assert "RaiseException" not in fallback
    assert "ShellExecute" not in fallback
    assert not re.search(r"^\s*RedirectionGuard\s*=\s*no\b", script, re.M | re.I)
