package main

import (
	"encoding/json"
	"net/http"
	"sync"
	"time"

	"github.com/gorilla/websocket"
)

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
// keyboard events coming back over the same WebSocket. The client acks each
// frame, which gives natural backpressure on slow mobile links.
func (a *App) handleRemote(w http.ResponseWriter, r *http.Request, dev *Device) {
	ws, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		return
	}
	defer ws.Close()

	var mu sync.Mutex
	cfg := remoteCfg{MaxW: 1280, Quality: 60}
	gen := 0
	var src source = &localSource{}
	if h := dialHelper(); h != nil {
		src = h
	}
	defer func() {
		mu.Lock()
		src.close()
		mu.Unlock()
	}()
	ack := make(chan struct{}, 8)
	done := make(chan struct{})

	state := func() (remoteCfg, int, source) {
		mu.Lock()
		defer mu.Unlock()
		return cfg, gen, src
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
			c, _, s := state()
			b := displayBounds(c.Display)
			ev := inEvent{T: m.T, B: m.B, D: m.D, N: m.N, S: m.S}
			switch m.T {
			case "m", "click":
				ev.X = b.Min.X + int(clamp01(m.X)*float64(b.Dx()-1))
				ev.Y = b.Min.Y + int(clamp01(m.Y)*float64(b.Dy()-1))
			case "w":
				ev.X, ev.Y = int(m.X), int(m.Y)
			case "b", "k", "txt":
			default:
				continue
			}
			s.input(ev)
		}
	}()

	// Up to maxInFlight picture messages may be on the wire unacknowledged. One
	// would stall for a full round trip per frame; more would let latency pile
	// up on a slow mobile link.
	const minInterval = 33 * time.Millisecond
	const maxInFlight = 2
	inFlight := 0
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
		c, g, s := state()
		msg, err := s.next(c, g)
		if err != nil {
			if _, viaHelper := s.(*helperSource); viaHelper {
				// Helper went away (service stopped/updated): carry on capturing directly.
				mu.Lock()
				src.close()
				src = &localSource{}
				gen++
				mu.Unlock()
				continue
			}
			time.Sleep(500 * time.Millisecond)
			continue
		}
		if msg != nil {
			_ = ws.SetWriteDeadline(time.Now().Add(15 * time.Second))
			if ws.WriteMessage(websocket.BinaryMessage, msg) != nil {
				return
			}
			if msg[0] != 2 {
				inFlight++
			}
		}
	drain:
		for {
			select {
			case <-ack:
				if inFlight > 0 {
					inFlight--
				}
			default:
				break drain
			}
		}
		for inFlight >= maxInFlight {
			select {
			case <-ack:
				inFlight--
			case <-done:
				return
			case <-time.After(5 * time.Second):
				inFlight = 0 // client stopped acking; resync rather than freeze
			}
		}
		if d := minInterval - time.Since(start); d > 0 {
			time.Sleep(d)
		}
	}
}
