package main

import (
	_ "embed"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
)

//go:embed emunas_app.py
var appPy []byte

//go:embed emunas.svg
var appSvg []byte

func hasCommand(name string) bool {
	_, err := exec.LookPath(name)
	return err == nil
}

func isGUI() bool {
	return os.Getenv("DISPLAY") != "" || os.Getenv("WAYLAND_DISPLAY") != ""
}

func askFirstRunQuestion() bool {
	msg := "¡Bienvenido a EmuNAS!\n\nEn este primer inicio se va a preparar automáticamente la interfaz gráfica (PySide6) en tu carpeta de usuario.\nNo requiere permisos de administrador y solo tardará unos segundos.\n\n¿Deseas continuar?"
	if !isGUI() {
		return true
	}
	if hasCommand("zenity") {
		cmd := exec.Command("zenity", "--question", "--width=480", "--title=EmuNAS — Primer Inicio", "--text="+msg)
		return cmd.Run() == nil
	}
	if hasCommand("kdialog") {
		cmd := exec.Command("kdialog", "--title", "EmuNAS — Primer Inicio", "--yesno", msg)
		return cmd.Run() == nil
	}
	return true
}

func showError(msg string) {
	if isGUI() {
		if hasCommand("zenity") {
			_ = exec.Command("zenity", "--error", "--width=480", "--title=EmuNAS", "--text="+msg).Run()
			return
		}
		if hasCommand("kdialog") {
			_ = exec.Command("kdialog", "--title", "EmuNAS", "--error", msg).Run()
			return
		}
	}
	fmt.Fprintln(os.Stderr, "ERROR:", msg)
}

func pythonHasQt(pyBin string) bool {
	cmd := exec.Command(pyBin, "-c", "import PySide6")
	if cmd.Run() == nil {
		return true
	}
	cmd2 := exec.Command(pyBin, "-c", "import PyQt6")
	return cmd2.Run() == nil
}

func setupVenvWithProgress(targetDir string) (string, error) {
	venvDir := filepath.Join(targetDir, "venv")
	pyBin := filepath.Join(venvDir, "bin", "python")
	pipBin := filepath.Join(venvDir, "bin", "pip")

	installScript := fmt.Sprintf(`set -e
if [ ! -x %q ]; then
    python3 -m venv %q 2>/dev/null || python3 -m venv --without-pip %q
fi
if ! %q --version >/dev/null 2>&1; then
    curl -sS https://bootstrap.pypa.io/get-pip.py -o %q/get-pip.py
    %q %q/get-pip.py --no-warn-script-location
    rm -f %q/get-pip.py
fi
%q install --quiet --upgrade pip
%q install --quiet PySide6
`, pyBin, venvDir, venvDir, pipBin, targetDir, pyBin, targetDir, targetDir, pipBin, pipBin)

	if isGUI() && hasCommand("zenity") {
		wrapped := fmt.Sprintf(`(
%s
) | zenity --progress --pulsate --auto-close --no-cancel --width=460 --title="EmuNAS" --text="Preparando interfaz gráfica por primera vez (PySide6)…\nEsto solo ocurre en el primer inicio."`, installScript)
		cmd := exec.Command("bash", "-c", wrapped)
		cmd.Stdout = os.Stdout
		cmd.Stderr = os.Stderr
		if err := cmd.Run(); err != nil {
			return "", err
		}
	} else {
		fmt.Println("-> Preparando entorno gráfico de EmuNAS (PySide6)...")
		cmd := exec.Command("bash", "-c", installScript)
		cmd.Stdout = os.Stdout
		cmd.Stderr = os.Stderr
		if err := cmd.Run(); err != nil {
			return "", err
		}
	}

	if !pythonHasQt(pyBin) {
		return "", fmt.Errorf("PySide6 no pudo importarse tras la instalación")
	}
	return pyBin, nil
}

func installDesktopShortcuts(targetDir, launcherPath string) {
	home, err := os.UserHomeDir()
	if err != nil {
		return
	}
	appsDir := filepath.Join(home, ".local", "share", "applications")
	_ = os.MkdirAll(appsDir, 0755)

	iconPath := filepath.Join(targetDir, "emunas.svg")
	entry := fmt.Sprintf(`[Desktop Entry]
Type=Application
Name=EmuNAS
GenericName=NAS ROMs Mounter for EmuDeck
Comment=Monta carpetas del NAS (NFS/SMB) y enlaza las ROMs en EmuDeck
Exec=%s
Icon=%s
Terminal=false
Categories=Utility;Game;
StartupNotify=true
`, launcherPath, iconPath)

	_ = os.WriteFile(filepath.Join(appsDir, "emunas.desktop"), []byte(entry), 0755)
	_ = os.WriteFile(filepath.Join(appsDir, "nas-roms.desktop"), []byte(entry), 0755)
}

func main() {
	home, err := os.UserHomeDir()
	if err != nil {
		fmt.Fprintln(os.Stderr, "Cannot determine user home directory:", err)
		os.Exit(1)
	}

	targetDir := filepath.Join(home, ".local", "share", "nas-roms")
	if err := os.MkdirAll(targetDir, 0755); err != nil {
		fmt.Fprintln(os.Stderr, "Cannot create app directory:", err)
		os.Exit(1)
	}

	pyFile := filepath.Join(targetDir, "emunas_app.py")
	legacyPyFile := filepath.Join(targetDir, "nas_roms_app.py")
	svgFile := filepath.Join(targetDir, "emunas.svg")
	legacySvgFile := filepath.Join(targetDir, "nas-roms.svg")

	_ = os.WriteFile(pyFile, appPy, 0755)
	_ = os.WriteFile(legacyPyFile, appPy, 0755)
	_ = os.WriteFile(svgFile, appSvg, 0644)
	_ = os.WriteFile(legacySvgFile, appSvg, 0644)

	// Find Python with PySide6 / PyQt6
	venvPy := filepath.Join(targetDir, "venv", "bin", "python")
	pythonExec := ""
	if pythonHasQt("python3") {
		pythonExec, _ = exec.LookPath("python3")
	} else if pythonHasQt(venvPy) {
		pythonExec = venvPy
	} else {
		// First launch setup
		isCliFlag := false
		for _, a := range os.Args[1:] {
			if strings.HasPrefix(a, "-") {
				isCliFlag = true
			}
		}
		if !isCliFlag && !askFirstRunQuestion() {
			os.Exit(0)
		}
		py, err := setupVenvWithProgress(targetDir)
		if err != nil {
			showError("No se pudo preparar el entorno gráfico (PySide6).\nComprueba que tienes conexión a Internet e inténtalo de nuevo.\n\nDetalle: " + err.Error())
			os.Exit(1)
		}
		pythonExec = py
	}

	launcher := filepath.Join(targetDir, "lanzador.sh")
	launcherContent := fmt.Sprintf("#!/usr/bin/env bash\ncd %q\nexec %q %q \"$@\"\n", targetDir, pythonExec, pyFile)
	_ = os.WriteFile(launcher, []byte(launcherContent), 0755)

	installDesktopShortcuts(targetDir, launcher)

	argv := append([]string{pythonExec, pyFile}, os.Args[1:]...)
	if err := syscall.Exec(pythonExec, argv, os.Environ()); err != nil {
		cmd := exec.Command(pythonExec, append([]string{pyFile}, os.Args[1:]...)...)
		cmd.Stdin = os.Stdin
		cmd.Stdout = os.Stdout
		cmd.Stderr = os.Stderr
		if err2 := cmd.Run(); err2 != nil {
			os.Exit(1)
		}
	}
}
