//go:build windows

package main

import (
	"errors"
	"fmt"
	"image"
	"os/exec"
	"syscall"
	"unsafe"

	"github.com/kbinani/screenshot"
	"golang.org/x/sys/windows"
)

var (
	user32  = windows.NewLazySystemDLL("user32.dll")
	shell32 = windows.NewLazySystemDLL("shell32.dll")

	procSendInput        = user32.NewProc("SendInput")
	procGetCursorPos     = user32.NewProc("GetCursorPos")
	procGetSystemMetrics = user32.NewProc("GetSystemMetrics")
	procSetDpiCtx        = user32.NewProc("SetProcessDpiAwarenessContext")
	procSetDPIAware      = user32.NewProc("SetProcessDPIAware")
	procSHFileOperation  = shell32.NewProc("SHFileOperationW")
)

func platformInit() {
	// Per-monitor DPI awareness so capture and pointer coordinates are real pixels.
	if procSetDpiCtx.Find() == nil {
		if r, _, _ := procSetDpiCtx.Call(^uintptr(3)); r != 0 { // DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 (-4)
			return
		}
	}
	procSetDPIAware.Call()
}

func driveRoots() []string {
	mask, err := windows.GetLogicalDrives()
	if err != nil {
		return []string{`C:\`}
	}
	var out []string
	for i := 0; i < 26; i++ {
		if mask&(1<<uint(i)) != 0 {
			out = append(out, fmt.Sprintf(`%c:\`, 'A'+i))
		}
	}
	return out
}

type shFileOp struct {
	hwnd   uintptr
	wFunc  uint32
	pFrom  *uint16
	pTo    *uint16
	fFlags uint16
	fAbort int32
	hMap   uintptr
	title  *uint16
}

// trash sends the path to the Recycle Bin so a remote delete can be undone on the PC.
func trash(p string) error {
	from, err := windows.UTF16FromString(p)
	if err != nil {
		return err
	}
	from = append(from, 0) // double-NUL terminated list
	op := shFileOp{
		wFunc:  3, // FO_DELETE
		pFrom:  &from[0],
		fFlags: 0x0040 | 0x0010 | 0x0400 | 0x0004, // ALLOWUNDO | NOCONFIRMATION | NOERRORUI | SILENT
	}
	r, _, _ := procSHFileOperation.Call(uintptr(unsafe.Pointer(&op)))
	if r != 0 {
		return fmt.Errorf("휴지통으로 이동 실패 (코드 %d)", r)
	}
	if op.fAbort != 0 {
		return errors.New("삭제가 취소되었습니다")
	}
	return nil
}

func openBrowser(url string) {
	_ = exec.Command("rundll32", "url.dll,FileProtocolHandler", url).Start()
}

func openFolder(p string) { _ = exec.Command("explorer.exe", p).Start() }

// ---- screen ----

func displayCount() int { return screenshot.NumActiveDisplays() }

func displayBounds(i int) image.Rectangle { return screenshot.GetDisplayBounds(i) }

func captureDisplay(i int) (*image.RGBA, error) {
	return screenshot.CaptureRect(screenshot.GetDisplayBounds(i))
}

func cursorPos() (int, int) {
	var pt struct{ X, Y int32 }
	procGetCursorPos.Call(uintptr(unsafe.Pointer(&pt)))
	return int(pt.X), int(pt.Y)
}

// ---- input ----

const (
	inputMouse    = 0
	inputKeyboard = 1

	mouseMove       = 0x0001
	mouseLeftDown   = 0x0002
	mouseLeftUp     = 0x0004
	mouseRightDown  = 0x0008
	mouseRightUp    = 0x0010
	mouseMiddleDown = 0x0020
	mouseMiddleUp   = 0x0040
	mouseWheel      = 0x0800
	mouseHWheel     = 0x1000
	mouseVirtDesk   = 0x4000
	mouseAbsolute   = 0x8000

	keyExtended = 0x0001
	keyUp       = 0x0002
	keyUnicode  = 0x0004
)

// Both structs are laid out to match the 40-byte INPUT union on 64-bit Windows.
type mouseInput struct {
	typ       uint32
	_         uint32
	dx, dy    int32
	mouseData uint32
	flags     uint32
	time      uint32
	_         uint32
	extra     uintptr
}

type keybdInput struct {
	typ   uint32
	_     uint32
	vk    uint16
	scan  uint16
	flags uint32
	time  uint32
	_     uint32
	extra uintptr
	_     [8]byte
}

// Compile-time proof that both layouts are exactly sizeof(INPUT) on 64-bit Windows.
var (
	_ [40]byte = [unsafe.Sizeof(mouseInput{})]byte{}
	_ [40]byte = [unsafe.Sizeof(keybdInput{})]byte{}
)

func metric(i int) int {
	r, _, _ := procGetSystemMetrics.Call(uintptr(i))
	return int(int32(r))
}

func sendMouse(in mouseInput) {
	in.typ = inputMouse
	procSendInput.Call(1, uintptr(unsafe.Pointer(&in)), unsafe.Sizeof(in))
}

func sendKey(in keybdInput) {
	in.typ = inputKeyboard
	procSendInput.Call(1, uintptr(unsafe.Pointer(&in)), unsafe.Sizeof(in))
}

func inputMove(x, y int) {
	vx, vy, vw, vh := metric(76), metric(77), metric(78), metric(79) // virtual desktop
	if vw <= 1 || vh <= 1 {
		return
	}
	sendMouse(mouseInput{
		dx:    int32((x - vx) * 65535 / (vw - 1)),
		dy:    int32((y - vy) * 65535 / (vh - 1)),
		flags: mouseMove | mouseAbsolute | mouseVirtDesk,
	})
}

func inputButton(btn int, down bool) {
	flags := [3][2]uint32{{mouseLeftUp, mouseLeftDown}, {mouseRightUp, mouseRightDown}, {mouseMiddleUp, mouseMiddleDown}}
	if btn < 0 || btn > 2 {
		return
	}
	i := 0
	if down {
		i = 1
	}
	sendMouse(mouseInput{flags: flags[btn][i]})
}

func inputWheel(dy, dx int) {
	if dy != 0 {
		sendMouse(mouseInput{mouseData: uint32(int32(dy)), flags: mouseWheel})
	}
	if dx != 0 {
		sendMouse(mouseInput{mouseData: uint32(int32(dx)), flags: mouseHWheel})
	}
}

var extendedVK = map[uint16]bool{0x21: true, 0x22: true, 0x23: true, 0x24: true, 0x25: true, 0x26: true, 0x27: true, 0x28: true, 0x2D: true, 0x2E: true, 0x5B: true, 0x5C: true}

func inputKey(vk int, down bool) {
	if vk <= 0 || vk > 0xFE {
		return
	}
	var flags uint32
	if extendedVK[uint16(vk)] {
		flags |= keyExtended
	}
	if !down {
		flags |= keyUp
	}
	sendKey(keybdInput{vk: uint16(vk), flags: flags})
}

func inputText(s string) {
	for _, u := range syscall.StringToUTF16(s) {
		if u == 0 {
			break
		}
		sendKey(keybdInput{scan: u, flags: keyUnicode})
		sendKey(keybdInput{scan: u, flags: keyUnicode | keyUp})
	}
}
