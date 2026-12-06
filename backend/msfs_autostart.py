"""Manage MSFS 2024 exe.xml autostart entry safely."""

from __future__ import annotations

import os
import shutil
import sys
import xml.etree.ElementTree as ET
from typing import Optional

ADDON_NAME = "SkyRadar24"


def get_msfs_exe_xml_path() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    steam_path = os.path.join(appdata, "Microsoft Flight Simulator 2024", "exe.xml")
    if os.path.exists(steam_path):
        return steam_path
    ms_store = os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
        "Packages", "Microsoft.Limitless_8wekyb3d8bbwe", "LocalCache", "exe.xml",
    )
    if os.path.exists(ms_store):
        return ms_store
    return steam_path


def get_launch_exe_path() -> str:
    if getattr(sys, "frozen", False):
        return sys.executable
    desktop_exe = os.path.join(os.path.expanduser("~"), "Desktop", "SkyRadar24", "SkyRadar24.exe")
    if os.path.exists(desktop_exe):
        return desktop_exe
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidate = os.path.join(root, "dist", "SkyRadar24", "SkyRadar24.exe")
    if os.path.exists(candidate):
        return candidate
    return sys.executable


def is_autostart_enabled() -> bool:
    p = get_msfs_exe_xml_path()
    if not os.path.exists(p):
        return False
    try:
        tree = ET.parse(p)
        for addon in tree.getroot().findall("Launch.Addon"):
            nm = addon.find("Name")
            dis = addon.find("Disabled")
            if nm is not None and (nm.text or "").strip() == ADDON_NAME:
                return not (dis is not None and (dis.text or "").strip().lower() == "true")
    except Exception:
        pass
    return False


def set_autostart(enabled: bool, start_in_tray: bool = True) -> bool:
    p = get_msfs_exe_xml_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    exe_path = get_launch_exe_path()

    try:
        if os.path.exists(p):
            bak = p + ".bak_skyradar24"
            if not os.path.exists(bak):
                shutil.copy2(p, bak)
            tree = ET.parse(p)
            root = tree.getroot()
        else:
            root = ET.Element("SimBase.Document", {"Type": "Launch", "version": "1,0"})
            ET.SubElement(root, "Descr").text = "Launch"
            ET.SubElement(root, "Filename").text = "EXE.xml"
            ET.SubElement(root, "Disabled").text = "False"
            ET.SubElement(root, "Launch.ManualLoad").text = "False"
            tree = ET.ElementTree(root)

        # Remove any existing SkyRadar24 entries first to avoid duplicates
        for addon in list(root.findall("Launch.Addon")):
            nm = addon.find("Name")
            if nm is not None and (nm.text or "").strip() == ADDON_NAME:
                root.remove(addon)

        if enabled:
            addon = ET.SubElement(root, "Launch.Addon")
            ET.SubElement(addon, "Name").text = ADDON_NAME
            ET.SubElement(addon, "Disabled").text = "False"
            ET.SubElement(addon, "Path").text = exe_path
            cmd_args = "--from-msfs --tray" if start_in_tray else "--from-msfs"
            if exe_path.lower().endswith("python.exe") or exe_path.lower().endswith("pythonw.exe"):
                main_py = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
                cmd_args = f'"{main_py}" {cmd_args}'
            ET.SubElement(addon, "CommandLine").text = cmd_args
            ET.SubElement(addon, "NewConsole").text = "False"

        try:
            ET.indent(tree, space="    ")
        except Exception:
            pass

        tmp = p + ".tmp"
        tree.write(tmp, encoding="utf-8", xml_declaration=True)
        os.replace(tmp, p)
        return True
    except Exception:
        return False
