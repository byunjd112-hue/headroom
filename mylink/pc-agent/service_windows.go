//go:build windows

package main

import (
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
	"golang.org/x/sys/windows/svc"
	"golang.org/x/sys/windows/svc/mgr"
)

const svcName = "MyLinkHelper"

var (
	procOpenInputDesktop = user32.NewProc("OpenInputDesktop")
	procSetThreadDesktop = user32.NewProc("SetThreadDesktop")
	procCloseDesktop     = user32.NewProc("CloseDesktop")
)

func helperSupported() bool { return true }

func programData() string {
	d := os.Getenv("ProgramData")
	if d == "" {
		d = `C:\ProgramData`
	}
	return filepath.Join(d, "MyLink")
}

func helperKeyPath() string { return filepath.Join(programData(), "helper.key") }

// installedExe lives under Program Files so that only administrators can
// replace the binary the service runs with system rights.
func installedExe() string {
	d := os.Getenv("ProgramFiles")
	if d == "" {
		d = `C:\Program Files`
	}
	return filepath.Join(d, "MyLink", "mylink.exe")
}

// ---- desktop-following thread (helper process only) ----

var deskCh chan func()

// startDeskThread dedicates one OS thread to capture and input. Before every
// job it attaches that thread to whichever desktop currently receives input,
// so it keeps working when Windows switches to the lock screen and back.
func startDeskThread() {
	deskCh = make(chan func())
	go func() {
		runtime.LockOSThread()
		var cur uintptr
		for f := range deskCh {
			if h, _, _ := procOpenInputDesktop.Call(0, 0, 0x10000000); h != 0 { // GENERIC_ALL
				if ok, _, _ := procSetThreadDesktop.Call(h); ok != 0 {
					if cur != 0 {
						procCloseDesktop.Call(cur)
					}
					cur = h
				} else {
					procCloseDesktop.Call(h)
				}
			}
			f()
		}
	}()
}

func onDesk(f func()) {
	if deskCh == nil {
		f()
		return
	}
	done := make(chan struct{})
	deskCh <- func() { defer close(done); f() }
	<-done
}

// ---- service ----

type helperService struct{}

func (helperService) Execute(_ []string, r <-chan svc.ChangeRequest, s chan<- svc.Status) (bool, uint32) {
	s <- svc.Status{State: svc.StartPending}
	_ = os.MkdirAll(programData(), 0o755)
	_ = os.WriteFile(helperKeyPath(), []byte(randHex(32)), 0o644)
	s <- svc.Status{State: svc.Running, Accepts: svc.AcceptStop | svc.AcceptShutdown}

	var proc windows.Handle
	var procSession uint32
	kill := func() {
		if proc != 0 {
			_ = windows.TerminateProcess(proc, 0)
			_ = windows.CloseHandle(proc)
			proc = 0
		}
	}
	ensure := func() {
		sid := windows.WTSGetActiveConsoleSessionId()
		if sid == 0xFFFFFFFF {
			return // no session attached to the screen right now
		}
		if proc != 0 {
			ev, _ := windows.WaitForSingleObject(proc, 0)
			if ev == uint32(windows.WAIT_TIMEOUT) && sid == procSession {
				return // still running in the right session
			}
			kill()
		}
		if h, err := spawnHelper(sid); err == nil {
			proc, procSession = h, sid
		}
	}
	ensure()
	tick := time.NewTicker(2 * time.Second)
	defer tick.Stop()
	for {
		select {
		case c := <-r:
			switch c.Cmd {
			case svc.Interrogate:
				s <- c.CurrentStatus
			case svc.Stop, svc.Shutdown:
				s <- svc.Status{State: svc.StopPending}
				kill()
				_ = os.Remove(helperKeyPath())
				return false, 0
			}
		case <-tick.C:
			ensure()
		}
	}
}

// spawnHelper starts `mylink -helper` with this service's system token, moved
// into the session that owns the physical screen.
func spawnHelper(session uint32) (windows.Handle, error) {
	var tok windows.Token
	if err := windows.OpenProcessToken(windows.CurrentProcess(), windows.TOKEN_ALL_ACCESS, &tok); err != nil {
		return 0, err
	}
	defer tok.Close()
	var dup windows.Token
	if err := windows.DuplicateTokenEx(tok, windows.MAXIMUM_ALLOWED, nil, windows.SecurityImpersonation, windows.TokenPrimary, &dup); err != nil {
		return 0, err
	}
	defer dup.Close()
	if err := windows.SetTokenInformation(dup, windows.TokenSessionId, (*byte)(unsafe.Pointer(&session)), 4); err != nil {
		return 0, err
	}
	exe, err := os.Executable()
	if err != nil {
		return 0, err
	}
	cmd, _ := windows.UTF16PtrFromString(`"` + exe + `" -helper`)
	desk, _ := windows.UTF16PtrFromString(`winsta0\default`)
	si := windows.StartupInfo{Desktop: desk}
	si.Cb = uint32(unsafe.Sizeof(si))
	var pi windows.ProcessInformation
	if err := windows.CreateProcessAsUser(dup, nil, cmd, nil, nil, false, windows.CREATE_NO_WINDOW, nil, nil, &si, &pi); err != nil {
		return 0, err
	}
	_ = windows.CloseHandle(pi.Thread)
	return pi.Process, nil
}

// ---- install / uninstall (run elevated) ----

func logInstall(format string, a ...any) {
	_ = os.MkdirAll(programData(), 0o755)
	if f, err := os.OpenFile(filepath.Join(programData(), "install.log"), os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644); err == nil {
		fmt.Fprintf(f, time.Now().Format("2006-01-02 15:04:05 ")+format+"\n", a...)
		f.Close()
	}
}

func removeService(m *mgr.Mgr) {
	s, err := m.OpenService(svcName)
	if err != nil {
		return
	}
	_, _ = s.Control(svc.Stop)
	for i := 0; i < 40; i++ {
		if st, err := s.Query(); err != nil || st.State == svc.Stopped {
			break
		}
		time.Sleep(250 * time.Millisecond)
	}
	_ = s.Delete()
	s.Close()
	time.Sleep(500 * time.Millisecond)
}

func installService() error {
	src, err := os.Executable()
	if err != nil {
		return err
	}
	m, err := mgr.Connect()
	if err != nil {
		return fmt.Errorf("관리자 권한이 필요합니다: %w", err)
	}
	defer m.Disconnect()
	removeService(m)

	dst := installedExe()
	if err := os.MkdirAll(filepath.Dir(dst), 0o755); err != nil {
		return err
	}
	in, err := os.Open(src)
	if err != nil {
		return err
	}
	defer in.Close()
	out, err := os.Create(dst)
	if err != nil {
		return err
	}
	if _, err := io.Copy(out, in); err != nil {
		out.Close()
		return err
	}
	if err := out.Close(); err != nil {
		return err
	}
	s, err := m.CreateService(svcName, dst, mgr.Config{
		StartType:   mgr.StartAutomatic,
		DisplayName: "MyLink Lock Screen Helper",
		Description: "Lets the paired MyLink phone see and unlock the Windows lock screen.",
	}, "-service")
	if err != nil {
		return err
	}
	defer s.Close()
	return s.Start()
}

func uninstallService() error {
	m, err := mgr.Connect()
	if err != nil {
		return fmt.Errorf("관리자 권한이 필요합니다: %w", err)
	}
	defer m.Disconnect()
	removeService(m)
	_ = os.Remove(installedExe())
	_ = os.Remove(helperKeyPath())
	return nil
}

// runSpecial handles the flags used by the service and by the elevated installer.
func runSpecial(service, install, uninstall bool) bool {
	switch {
	case service:
		_ = svc.Run(svcName, helperService{})
	case install:
		if err := installService(); err != nil {
			logInstall("install failed: %v", err)
			os.Exit(1)
		}
		logInstall("installed")
	case uninstall:
		if err := uninstallService(); err != nil {
			logInstall("uninstall failed: %v", err)
			os.Exit(1)
		}
		logInstall("uninstalled")
	default:
		return false
	}
	return true
}

const runKey = `Software\Microsoft\Windows\CurrentVersion\Run`

// setHelperInstalled is called from the admin page (not elevated). It registers
// or removes the per-user autostart entry, then re-launches this program with a
// UAC prompt to install or remove the service.
func setHelperInstalled(on bool) error {
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	if k, _, err := registry.CreateKey(registry.CURRENT_USER, runKey, registry.SET_VALUE); err == nil {
		if on {
			_ = k.SetStringValue("MyLink", `"`+exe+`" -no-browser`)
		} else {
			_ = k.DeleteValue("MyLink")
		}
		k.Close()
	}
	arg := "-uninstall-service"
	if on {
		arg = "-install-service"
	}
	verb, _ := windows.UTF16PtrFromString("runas")
	file, _ := windows.UTF16PtrFromString(exe)
	args, _ := windows.UTF16PtrFromString(arg)
	if err := windows.ShellExecute(0, verb, file, args, nil, 0); err != nil {
		return errors.New("관리자 권한 확인이 취소되었습니다")
	}
	return nil
}
