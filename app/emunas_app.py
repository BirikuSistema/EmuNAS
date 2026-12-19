#!/usr/bin/env python3
"""
EmuNAS v4.0 Suite — Lightweight CLI & GUI Entrypoint.
"""
import argparse
import fcntl
import getpass
import os
import socket
import sys
from pathlib import Path

try:
    from PySide6 import QtCore, QtWidgets
except ImportError:  # pragma: no cover
    try:
        from PyQt6 import QtCore, QtWidgets
    except ImportError:
        QtCore = QtWidgets = None

from emunas import APP_ID, APP_TITLE, VERSION
from emunas.config import load_cfg, save_cfg
from emunas.services.mounts import apply_config, apply_links, get_status, repair, trigger_and_verify_mount, uninstall
from emunas.services.network import port_open
from emunas.services.saves import sync_saves_for_share
from emunas.services.storage import reconcile_all_emulator_profiles
from emunas.services.updater import check_for_updates, perform_update
from emunas.system import UID, USER, Root, valid_host, write_log


def run_cli(args) -> int:
    cfg = load_cfg()
    if args.status:
        st = get_status(print, cfg)
        print(f"=== {APP_TITLE} v{VERSION} ===")
        print(f"NAS Host:     {cfg.get('nas_ip') or '(not set)'}")
        print(f"NAS Online:   {'YES' if st['nas'] else 'NO'}")
        print(f"NFS Client:   {'Installed' if st['nfs'] else 'Missing'}")
        print(f"SMB Client:   {'Installed' if st['cifs'] else 'Missing'}")
        for s in cfg.get("shares", []):
            info = st["shares"].get(s["id"], {})
            state = "MOUNTED" if info.get("mounted") else "UNMOUNTED"
            print(f"  - {s['name']} ({s['remote']}): {state}")
        return 0

    if args.update:
        try:
            info = check_for_updates(print)
            if not info.get("available"):
                print(f"{APP_TITLE} is already up to date (v{VERSION}).")
                return 0
            print(f"Updating {APP_TITLE} from v{VERSION} to v{info['latest']}...")
            res = perform_update(print, info)
            print(f"Updated successfully to v{res['version']}.")
            return 0
        except Exception as e:  # noqa: BLE001
            print(f"Update failed: {e}", file=sys.stderr)
            return 1

    if args.verify_links:
        for s in cfg.get("shares", [])[:1]:
            trigger_and_verify_mount(s, timeout_sec=10, require_subdir=False)
        errs = apply_links(print, cfg)
        reconcile_all_emulator_profiles(cfg, log=print)
        for e in errs:
            print(f"Link warning: {e}", file=sys.stderr)
        return 0 if not errs else 1

    if args.sync_saves:
        shares = [s for s in cfg.get("shares", []) if s.get("sync_saves")]
        if not shares:
            return 0
        host = cfg.get("nas_ip", "").strip()
        if not valid_host(host) or not (port_open(host, 2049, 1.5) or port_open(host, 445, 1.5)):
            write_log("Auto saves sync skipped: NAS unreachable.")
            return 0
        rc = 0
        for s in shares:
            try:
                res = sync_saves_for_share(print, cfg, s)
                save_cfg(cfg)
                msg = f"Saves sync ({s['name']}): +{res['uploaded']} up, +{res['downloaded']} down"
                print(msg)
                write_log(msg)
            except Exception as e:  # noqa: BLE001
                err = f"Saves sync error ({s['name']}): {e}"
                print(err, file=sys.stderr)
                write_log(err)
                rc = 1
        return rc

    root = Root()
    if not root.check_nopasswd():
        pw = getpass.getpass(f"[sudo] password for {USER}: ")
        if not root.validate(pw):
            print("Invalid sudo password.", file=sys.stderr)
            return 1
    if args.repair:
        repair(print, root, cfg)
    elif args.apply:
        apply_config(print, root, cfg, None)
    elif args.uninstall:
        uninstall(print, root, cfg, purge_app=False)
    return 0


class SingleInstance:
    """Ensures only one GUI instance runs per user; focuses the existing window if launched again."""

    def __init__(self):
        self.lock_path = f"/tmp/emunas-{UID}.lock"
        self.sock_path = f"/tmp/emunas-{UID}.sock"
        self.lock_file = None
        self.server = None
        self.timer = None

    def try_acquire_or_raise(self) -> bool:
        self.lock_file = open(self.lock_path, "w", encoding="utf-8")
        try:
            fcntl.flock(self.lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(1.0)
                    client.connect(self.sock_path)
                    client.sendall(b"RAISE\n")
            except OSError:
                pass
            return False

        try:
            if os.path.exists(self.sock_path):
                os.unlink(self.sock_path)
            self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.server.bind(self.sock_path)
            self.server.listen(5)
            self.server.setblocking(False)
        except OSError:
            self.server = None
        return True

    def watch_window(self, window: "QtWidgets.QMainWindow"):
        if self.server is None or QtCore is None:
            return
        self.timer = QtCore.QTimer(window)
        self.timer.setInterval(250)

        def check_incoming():
            if self.server is None:
                return
            try:
                conn, _ = self.server.accept()
                with conn:
                    Qt = QtCore.Qt
                    window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized | Qt.WindowState.WindowActive)
                    window.show()
                    window.raise_()
                    window.activateWindow()
            except (BlockingIOError, OSError):
                pass

        self.timer.timeout.connect(check_incoming)
        self.timer.start()

    def cleanup(self):
        try:
            if self.timer is not None:
                self.timer.stop()
                self.timer = None
        except RuntimeError:
            self.timer = None
        try:
            if self.server:
                self.server.close()
                self.server = None
            if os.path.exists(self.sock_path):
                os.unlink(self.sock_path)
            if self.lock_file:
                self.lock_file.close()
                self.lock_file = None
        except OSError:
            pass


def main():
    parser = argparse.ArgumentParser(description=f"{APP_TITLE} — Autonomous Emulation & NAS Suite")
    parser.add_argument("--status", action="store_true", help="Show current mount status")
    parser.add_argument("--update", action="store_true", help="Check and install EmuNAS updates from GitHub")
    parser.add_argument("--sync-saves", action="store_true", help="Backup and sync saves with mounted NAS")
    parser.add_argument("--verify-links", action="store_true", help="Verify and repair local NAS symlinks and emulator profiles")
    parser.add_argument("--repair", action="store_true", help="Repair packages and remount")
    parser.add_argument("--apply", action="store_true", help="Apply saved configuration")
    parser.add_argument("--uninstall", action="store_true", help="Remove mounts and restore folders")
    parser.add_argument("--version", action="version", version=f"{APP_TITLE} {VERSION}")
    args = parser.parse_args()

    if os.geteuid() == 0:
        print("Please run EmuNAS as your normal user (e.g. deck), not as root.")
        sys.exit(1)

    if args.status or args.update or args.sync_saves or args.verify_links or args.repair or args.apply or args.uninstall:
        sys.exit(run_cli(args))

    if QtWidgets is None:
        print("Error: PySide6 or PyQt6 is required for the graphical interface.", file=sys.stderr)
        sys.exit(1)

    from emunas.ui.main_window import MainWindow
    from emunas.ui.theme import UNIFIED_QSS, create_app_icon, install_system_icons_and_desktop

    single = SingleInstance()
    if not single.try_acquire_or_raise():
        sys.exit(0)

    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setDesktopFileName(APP_ID)
    app.setStyleSheet(UNIFIED_QSS)
    app.aboutToQuit.connect(single.cleanup)

    icon = create_app_icon()
    app.setWindowIcon(icon)
    install_system_icons_and_desktop()

    w = MainWindow(icon, single=single)
    single.watch_window(w)
    w.show()
    rc = app.exec()
    single.cleanup()
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except OSError:
        pass
    os._exit(rc)


if __name__ == "__main__":
    main()
