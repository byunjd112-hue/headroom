//go:build !windows

package main

import (
	"errors"
	"image"
	"image/color"
	"log"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"time"
)

// Non-Windows builds exist only so the agent can be developed and tested on
// Linux/macOS: files work for real, the screen is a synthetic test pattern and
// input events are recorded instead of injected.

func platformInit() {}

func startDeskThread()      {}
func onDesk(f func())       { f() }
func helperKeyPath() string { return filepath.Join(os.TempDir(), "mylink-helper.key") }
func helperSupported() bool { return false }

func setHelperInstalled(bool) error { return errors.New("Windows에서만 지원합니다") }

// runSpecial handles Windows-only service flags; nothing to do elsewhere.
func runSpecial(service, install, uninstall bool) bool { return false }

func driveRoots() []string { return []string{"/"} }

func trash(p string) error { return os.RemoveAll(p) }

func openBrowser(url string) { _ = exec.Command("xdg-open", url).Start() }
func openFolder(p string)    { _ = exec.Command("xdg-open", p).Start() }

var fake struct {
	sync.Mutex
	x, y   int
	events []string
}

func displayCount() int { return 1 }

func displayBounds(int) image.Rectangle { return image.Rect(0, 0, 1280, 720) }

func captureDisplay(int) (*image.RGBA, error) {
	img := image.NewRGBA(image.Rect(0, 0, 1280, 720))
	bar := int(time.Now().UnixMilli()/20) % 1280
	fake.Lock()
	cx, cy := fake.x, fake.y
	fake.Unlock()
	for y := 0; y < 720; y++ {
		for x := 0; x < 1280; x++ {
			c := color.RGBA{uint8(x / 5), uint8(y / 3), 90, 255}
			if x >= bar && x < bar+8 {
				c = color.RGBA{255, 255, 255, 255}
			}
			if (x-cx)*(x-cx)+(y-cy)*(y-cy) < 144 {
				c = color.RGBA{255, 40, 40, 255}
			}
			img.SetRGBA(x, y, c)
		}
	}
	return img, nil
}

func cursorPos() (int, int) {
	fake.Lock()
	defer fake.Unlock()
	return fake.x, fake.y
}

func record(format string, a ...any) {
	log.Printf("[입력 테스트] "+format, a...)
}

func inputMove(x, y int) {
	fake.Lock()
	fake.x, fake.y = x, y
	fake.Unlock()
}
func inputButton(btn int, down bool) { record("button %d down=%v", btn, down) }
func inputWheel(dy, dx int)          { record("wheel %d %d", dy, dx) }
func inputKey(vk int, down bool)     { record("key %#x down=%v", vk, down) }
func inputText(s string)             { record("text %q", s) }
