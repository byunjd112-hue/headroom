package main

import (
	"bytes"
	"encoding/json"
	"hash/maphash"
	"image"
	"image/jpeg"
	"net/http"
	"sync"
	"time"

	"github.com/gorilla/websocket"
	"golang.org/x/image/draw"
)

var hashSeed = maphash.MakeSeed()

type remoteCfg struct {
	Display int `json:"display"`
	MaxW    int `json:"maxw"`
	Quality int `json:"q"`
}

type remoteMsg struct {
	T string  `json:"t"`
	X float64 `json:"x"`
	Y float64 `json:"y"`
	B int     `json:"b"`
	D bool    `json:"d"`
	N int     `json:"n"`
	S string  `json:"s"`
	remoteCfg
}

func clamp01(v float64) float64 {
	if v < 0 {
		return 0
	}
	if v > 1 {
		return 1
	}
	return v
}

// handleRemote streams the PC screen as JPEG frames and applies pointer and
// keyboard events coming back over the same WebSocket.
//
// Wire format, server -> client (binary): [kind][cursorX u16][cursorY u16][jpeg…]
// kind 1 = frame + cursor, kind 2 = cursor only. Cursor is 0..65534 across the
// display, 65535 = off this display. The client acks each frame, which gives
// natural backpressure on slow mobile links.
func (a *App) handleRemote(w http.ResponseWriter, r *http.Request, dev *Device) {
	ws, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		return
	}
	defer ws.Close()

	var mu sync.Mutex
	cfg := remoteCfg{MaxW: 1280, Quality: 60}
	gen := 0
	ack := make(chan struct{}, 1)
	done := make(chan struct{})

	getCfg := func() (remoteCfg, int) {
		mu.Lock()
		defer mu.Unlock()
		return cfg, gen
	}

	n := displayCount()
	type disp struct {
		W int `json:"w"`
		H int `json:"h"`
	}
	disps := make([]disp, n)
	for i := range disps {
		b := displayBounds(i)
		disps[i] = disp{b.Dx(), b.Dy()}
	}
	hello, _ := json.Marshal(map[string]any{"t": "info", "displays": disps, "control": a.store.AllowControl()})
	if ws.WriteMessage(websocket.TextMessage, hello) != nil {
		return
	}

	go func() {
		defer close(done)
		for {
			_, data, err := ws.ReadMessage()
			if err != nil {
				return
			}
			var m remoteMsg
			if json.Unmarshal(data, &m) != nil {
				continue
			}
			switch m.T {
			case "ack":
				select {
				case ack <- struct{}{}:
				default:
				}
				continue
			case "cfg":
				mu.Lock()
				if m.Display >= 0 && m.Display < n {
					cfg.Display = m.Display
				}
				if m.MaxW >= 320 && m.MaxW <= 3840 {
					cfg.MaxW = m.MaxW
				}
				if m.Quality >= 20 && m.Quality <= 95 {
					cfg.Quality = m.Quality
				}
				gen++
				mu.Unlock()
				continue
			}
			if !a.store.AllowControl() {
				continue // view-only: drop every input event
			}
			c, _ := getCfg()
			b := displayBounds(c.Display)
			px := b.Min.X + int(clamp01(m.X)*float64(b.Dx()-1))
			py := b.Min.Y + int(clamp01(m.Y)*float64(b.Dy()-1))
			switch m.T {
			case "m":
				inputMove(px, py)
			case "b":
				inputButton(m.B, m.D)
			case "click":
				inputMove(px, py)
				cnt := m.N
				if cnt < 1 || cnt > 3 {
					cnt = 1
				}
				for i := 0; i < cnt; i++ {
					inputButton(m.B, true)
					inputButton(m.B, false)
				}
			case "w":
				inputWheel(int(m.Y), int(m.X))
			case "k":
				inputKey(m.B, m.D)
			case "txt":
				if len(m.S) <= 2000 {
					inputText(m.S)
				}
			}
		}
	}()

	var lastHash uint64
	lastGen := -1
	lastCur := [2]uint16{0xFFFF, 0xFFFF}
	var buf bytes.Buffer
	var scaled *image.RGBA
	const minInterval = 50 * time.Millisecond

	for {
		start := time.Now()
		select {
		case <-done:
			return
		default:
		}
		if !a.store.Valid(dev.ID) {
			return // device was unpaired: cut the live session immediately
		}
		c, g := getCfg()
		b := displayBounds(c.Display)
		img, err := captureDisplay(c.Display)
		if err != nil || b.Dx() < 2 || b.Dy() < 2 {
			time.Sleep(500 * time.Millisecond)
			continue
		}
		cx, cy := cursorPos()
		cur := [2]uint16{0xFFFF, 0xFFFF}
		if image.Pt(cx, cy).In(b) {
			cur[0] = uint16((cx - b.Min.X) * 65534 / (b.Dx() - 1))
			cur[1] = uint16((cy - b.Min.Y) * 65534 / (b.Dy() - 1))
		}
		head := []byte{1, byte(cur[0] >> 8), byte(cur[0]), byte(cur[1] >> 8), byte(cur[1])}

		h := maphash.Bytes(hashSeed, img.Pix)
		switch {
		case h != lastHash || g != lastGen:
			lastHash, lastGen, lastCur = h, g, cur
			src := img
			if img.Bounds().Dx() > c.MaxW {
				dw := c.MaxW
				dh := img.Bounds().Dy() * dw / img.Bounds().Dx()
				if scaled == nil || scaled.Bounds().Dx() != dw || scaled.Bounds().Dy() != dh {
					scaled = image.NewRGBA(image.Rect(0, 0, dw, dh))
				}
				draw.ApproxBiLinear.Scale(scaled, scaled.Bounds(), img, img.Bounds(), draw.Src, nil)
				src = scaled
			}
			buf.Reset()
			buf.Write(head)
			if jpeg.Encode(&buf, src, &jpeg.Options{Quality: c.Quality}) != nil {
				return
			}
			_ = ws.SetWriteDeadline(time.Now().Add(15 * time.Second))
			if ws.WriteMessage(websocket.BinaryMessage, buf.Bytes()) != nil {
				return
			}
			select {
			case <-ack:
			case <-done:
				return
			case <-time.After(5 * time.Second):
			}
		case cur != lastCur:
			lastCur = cur
			head[0] = 2
			_ = ws.SetWriteDeadline(time.Now().Add(15 * time.Second))
			if ws.WriteMessage(websocket.BinaryMessage, head) != nil {
				return
			}
		}
		if d := minInterval - time.Since(start); d > 0 {
			time.Sleep(d)
		}
	}
}
