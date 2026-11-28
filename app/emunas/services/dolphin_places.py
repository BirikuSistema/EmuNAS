"""Dolphin file manager sidebar bookmarks (user-places.xbel)."""
from pathlib import Path
from typing import Optional
import xml.etree.ElementTree as ET

from ..config import USER_PLACES_FILE, share_source_dir


def _register_xbel_namespaces():
    ET.register_namespace("bookmark", "http://www.freedesktop.org/standards/desktop-bookmarks")
    ET.register_namespace("kdepriv", "http://www.kde.org/kdepriv")
    ET.register_namespace("mime", "http://www.freedesktop.org/standards/shared-mime-info")


def _is_emunas_bookmark(bm: ET.Element) -> bool:
    href = bm.get("href", "")
    if "/mounts/NAS/" in href:
        return True
    info = bm.find("info")
    if info is not None:
        for md in info.findall("metadata"):
            for child in md:
                if child.tag.endswith("emunas-managed") and (child.text or "").strip().lower() == "true":
                    return True
    return False


def _load_or_create_xbel(places_file: Path):
    _register_xbel_namespaces()
    if places_file.is_file():
        try:
            tree = ET.parse(places_file)
            root_el = tree.getroot()
            return tree, root_el
        except (ET.ParseError, OSError):
            pass
    root_el = ET.Element("xbel")
    tree = ET.ElementTree(root_el)
    return tree, root_el


def _write_xbel(tree: ET.ElementTree, root_el: ET.Element, places_file: Path):
    places_file.parent.mkdir(parents=True, exist_ok=True)
    try:
        ET.indent(tree, space="  ")
    except AttributeError:
        pass
    tree.write(places_file, encoding="utf-8", xml_declaration=True)


def _make_emunas_bookmark(s: dict) -> ET.Element:
    bm = ET.Element("bookmark", {"href": share_source_dir(s).as_uri()})
    title = ET.SubElement(bm, "title")
    title.text = f"NAS · {s['name']}"
    info = ET.SubElement(bm, "info")
    md_fd = ET.SubElement(info, "metadata", {"owner": "http://freedesktop.org"})
    icon = ET.SubElement(md_fd, "{http://www.freedesktop.org/standards/desktop-bookmarks}icon", {"name": "folder-remote"})
    icon.text = ""
    md_kde = ET.SubElement(info, "metadata", {"owner": "http://www.kde.org"})
    ET.SubElement(md_kde, "{http://www.kde.org/kdepriv}emunas-managed").text = "true"
    return bm


def sync_dolphin_places(cfg: dict, places_file: Optional[Path] = None):
    pf = places_file or USER_PLACES_FILE
    tree, root_el = _load_or_create_xbel(pf)
    for bm in list(root_el.findall("bookmark")):
        if _is_emunas_bookmark(bm):
            root_el.remove(bm)
    for s in cfg.get("shares", []):
        if s.get("dolphin_bookmark", True):
            root_el.append(_make_emunas_bookmark(s))
    _write_xbel(tree, root_el, pf)


def remove_all_dolphin_places(places_file: Optional[Path] = None):
    pf = places_file or USER_PLACES_FILE
    if not pf.is_file():
        return
    tree, root_el = _load_or_create_xbel(pf)
    changed = False
    for bm in list(root_el.findall("bookmark")):
        if _is_emunas_bookmark(bm):
            root_el.remove(bm)
            changed = True
    if changed:
        _write_xbel(tree, root_el, pf)
