package main

import (
	"bytes"
	_ "embed"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"
)

//go:embed emunas.pyz
var appPyz []byte

//go:embed emunas/__init__.py
var appInitPy []byte

//go:embed emunas.svg
var appSvg []byte

var versionRe = regexp.MustCompile(`(?m)^VERSION\s*=\s*["'](\d+)\.(\d+)\.(\d+)["']`)

func extractVersion(data []byte) [3]int {
	m := versionRe.FindSubmatch(data)
	if len(m) != 4 {
		return [3]int{0, 0, 0}
	}
	var out [3]int
	for i := 0; i < 3; i++ {
		v, _ := strconv.Atoi(string(m[i+1]))
		out[i] = v
	}
	return out
}

func versionLess(a, b [3]int) bool {
	for i := 0; i < 3; i++ {
		if a[i] != b[i] {
			return a[i] < b[i]
		}
	}
	return false
}

func isSpanish() bool {
	for _, k := range []string{"LC_ALL", "LC_MESSAGES", "LANG"} {
		v := strings.ToLower(os.Getenv(k))
		if v != "" {
			return strings.HasPrefix(v, "es")
		}
	}
	return false
}

func msg(es, en string) string {
	if isSpanish() {
		return es
	}
	return en
}

func hasCommand(name string) bool {
	_, err := exec.LookPath(name)
	return err == nil
}

func isGUI() bool {
	return os.Getenv("DISPLAY") != "" || os.Getenv("WAYLAND_DISPLAY") != ""
}

func askFirstRunQuestion() bool {
	text := msg(
		"Bienvenido a EmuNAS.\n\nEn este primer inicio se va a preparar automáticamente la interfaz gráfica en tu carpeta de usuario.\nSolo tardará unos segundos. ¿Continuar?",
		"Welcome to EmuNAS.\n\nOn this first launch, the graphical interface (PySide6) will be set up automatically in your user directory.\nThis only happens once and takes a few seconds. Continue?",
	)
	title := msg("EmuNAS — Primer inicio", "EmuNAS — First Launch")
	if !isGUI() {
		return true
	}
	if hasCommand("zenity") {
		return exec.Command("zenity", "--question", "--width=440", "--title="+title, "--text="+text).Run() == nil
	}
	if hasCommand("kdialog") {
		return exec.Command("kdialog", "--title", title, "--yesno", text).Run() == nil
	}
	return true
}

func showError(text string) {
	if isGUI() {
		if hasCommand("zenity") {
			_ = exec.Command("zenity", "--error", "--width=460", "--title=EmuNAS", "--text="+text).Run()
			return
		}
		if hasCommand("kdialog") {
			_ = exec.Command("kdialog", "--title", "EmuNAS", "--error", text).Run()
			return
		}
	}
	fmt.Fprintln(os.Stderr, "ERROR:", text)
}

func pythonHasQt(pyBin string) bool {
	if exec.Command(pyBin, "-c", "import PySide6").Run() == nil {
		return true
	}
	return exec.Command(pyBin, "-c", "import PyQt6").Run() == nil
}

func setupVenvWithProgress(home, targetDir string) (string, error) {
	venvDir := filepath.Join(targetDir, "venv")
	pyBin := filepath.Join(venvDir, "bin", "python")
	pipBin := filepath.Join(venvDir, "bin", "pip")
	logDir := filepath.Join(home, ".config", "nas-roms")
	_ = os.MkdirAll(logDir, 0755)
	setupLog := filepath.Join(logDir, "setup.log")

	installScript := fmt.Sprintf(`set -e
exec > >(tee %q) 2>&1
if [ ! -x %q ]; then
    python3 -m venv %q 2>/dev/null || python3 -m venv --without-pip %q
fi
if ! %q --version >/dev/null 2>&1; then
    curl -fsSL https://bootstrap.pypa.io/get-pip.py -o %q/get-pip.py
    %q %q/get-pip.py --no-warn-script-location
    rm -f %q/get-pip.py
fi
%q install --quiet --upgrade pip
%q install --quiet PySide6
`, setupLog, pyBin, venvDir, venvDir, pipBin, targetDir, pyBin, targetDir, targetDir, pipBin, pipBin)

	progressText := msg(
		"Preparando interfaz gráfica por primera vez…\\nEsto solo ocurre en el primer inicio.",
		"Setting up graphical interface for the first time…\\nThis only happens on first launch.",
	)

	var err error
	if isGUI() && hasCommand("zenity") {
		wrapped := fmt.Sprintf(`set -o pipefail
(
%s
) | zenity --progress --pulsate --auto-close --no-cancel --width=420 --title="EmuNAS" --text=%q`, installScript, progressText)
		cmd := exec.Command("bash", "-c", wrapped)
		err = cmd.Run()
	} else {
		fmt.Println(msg("-> Preparando entorno gráfico de EmuNAS (PySide6)...", "-> Setting up EmuNAS GUI environment (PySide6)..."))
		cmd := exec.Command("bash", "-c", installScript)
		cmd.Stdout = os.Stdout
		cmd.Stderr = os.Stderr
		err = cmd.Run()
	}

	if err != nil {
		tail := ""
		if b, rErr := os.ReadFile(setupLog); rErr == nil {
			lines := strings.Split(strings.TrimSpace(string(b)), "\n")
			if len(lines) > 8 {
				lines = lines[len(lines)-8:]
			}
			tail = strings.Join(lines, "\n")
		}
		return "", fmt.Errorf("%v\n%s", err, tail)
	}

	if !pythonHasQt(pyBin) {
		return "", fmt.Errorf("PySide6 could not be imported after installation")
	}
	return pyBin, nil
}

func installDesktopShortcuts(home, targetDir, launcherPath string) {
	appsDir := filepath.Join(home, ".local", "share", "applications")
	svgIconDir := filepath.Join(home, ".local", "share", "icons", "hicolor", "scalable", "apps")
	_ = os.MkdirAll(appsDir, 0755)
	_ = os.MkdirAll(svgIconDir, 0755)

	_ = os.WriteFile(filepath.Join(svgIconDir, "emunas.svg"), appSvg, 0644)

	iconPath := filepath.Join(targetDir, "emunas.png")
	if _, err := os.Stat(iconPath); err != nil {
		iconPath = filepath.Join(targetDir, "emunas.svg")
	}

	entry := fmt.Sprintf(`[Desktop Entry]
Type=Application
Name=EmuNAS
GenericName=EmuNAS Emulation & NAS Suite
Comment=Autonomous emulation & NAS storage suite for SteamOS and Linux
Exec=%s
Icon=%s
Terminal=false
Categories=Game;Utility;
StartupNotify=true
StartupWMClass=emunas
`, launcherPath, iconPath)

	_ = os.WriteFile(filepath.Join(appsDir, "emunas.desktop"), []byte(entry), 0755)
	_ = os.WriteFile(filepath.Join(appsDir, "nas-roms.desktop"), []byte(entry), 0755)
}

func main() {
	if os.Geteuid() == 0 {
		fmt.Fprintln(os.Stderr, msg(
			"Ejecuta EmuNAS con tu usuario normal (ej. deck), no como root.",
			"Please run EmuNAS as your normal user (e.g. deck), not as root.",
		))
		os.Exit(1)
	}

	home, err := os.UserHomeDir()
	if err != nil {
		fmt.Fprintln(os.Stderr, "Cannot determine user home directory:", err)
		os.Exit(1)
	}

	exePath := os.Getenv("APPIMAGE")
	if exePath == "" {
		if ep, epErr := os.Executable(); epErr == nil {
			exePath = ep
		}
	}
	if exePath != "" {
		if resolved, rErr := filepath.EvalSymlinks(exePath); rErr == nil && resolved != "" {
			exePath = resolved
		}
		confDir := filepath.Join(home, ".config", "nas-roms")
		_ = os.MkdirAll(confDir, 0755)
		_ = os.WriteFile(filepath.Join(confDir, "appimage_path"), []byte(exePath+"\n"), 0644)
		_ = os.Setenv("EMUNAS_APPIMAGE_PATH", exePath)
	}

	targetDir := filepath.Join(home, ".local", "share", "nas-roms")
	if err := os.MkdirAll(targetDir, 0755); err != nil {
		fmt.Fprintln(os.Stderr, "Cannot create app directory:", err)
		os.Exit(1)
	}

	pyzFile := filepath.Join(targetDir, "emunas.pyz")
	verFile := filepath.Join(targetDir, "version.txt")
	svgFile := filepath.Join(targetDir, "emunas.svg")

	existingVerBytes, vErr := os.ReadFile(verFile)
	existingPyz, pErr := os.ReadFile(pyzFile)
	shouldWrite := pErr != nil || vErr != nil || !versionLess(extractVersion(appInitPy), extractVersion(existingVerBytes))
	if shouldWrite {
		if pErr == nil && !bytes.Equal(existingPyz, appPyz) {
			_ = exec.Command("pkill", "-f", pyzFile).Run()
			_ = exec.Command("pkill", "-f", filepath.Join(targetDir, "emunas_app.py")).Run()
			time.Sleep(250 * time.Millisecond)
		}
		_ = os.WriteFile(pyzFile, appPyz, 0755)
		_ = os.WriteFile(verFile, appInitPy, 0644)
	}
	_ = os.WriteFile(svgFile, appSvg, 0644)

	venvPy := filepath.Join(targetDir, "venv", "bin", "python")
	pythonExec := ""
	if pythonHasQt("python3") {
		pythonExec, _ = exec.LookPath("python3")
	} else if pythonHasQt(venvPy) {
		pythonExec = venvPy
	} else {
		isCliFlag := false
		for _, a := range os.Args[1:] {
			if strings.HasPrefix(a, "-") {
				isCliFlag = true
			}
		}
		if !isCliFlag && !askFirstRunQuestion() {
			os.Exit(0)
		}
		py, err := setupVenvWithProgress(home, targetDir)
		if err != nil {
			showError(msg(
				"No se pudo preparar el entorno gráfico (PySide6).\nComprueba tu conexión a Internet.\n\nDetalle:\n",
				"Could not set up the GUI environment (PySide6).\nPlease check your Internet connection.\n\nDetails:\n",
			) + err.Error())
			os.Exit(1)
		}
		pythonExec = py
	}

	launcher := filepath.Join(targetDir, "lanzador.sh")
	launcherContent := fmt.Sprintf("#!/usr/bin/env bash\ncd %q\nexec %q %q \"$@\"\n", targetDir, pythonExec, pyzFile)
	_ = os.WriteFile(launcher, []byte(launcherContent), 0755)

	installDesktopShortcuts(home, targetDir, launcher)

	argv := append([]string{pythonExec, pyzFile}, os.Args[1:]...)
	if err := syscall.Exec(pythonExec, argv, os.Environ()); err != nil {
		cmd := exec.Command(pythonExec, append([]string{pyzFile}, os.Args[1:]...)...)
		cmd.Stdin = os.Stdin
		cmd.Stdout = os.Stdout
		cmd.Stderr = os.Stderr
		if err2 := cmd.Run(); err2 != nil {
			os.Exit(1)
		}
	}
}
