package main

import (
	"bytes"
	"errors"
	"hash/maphash"
	"image"
	"image/jpeg"

	"golang.org/x/image/draw"
)

var hashSeed = maphash.MakeSeed()

type remoteCfg struct {
	Display int `json:"display"`
	MaxW    int `json:"maxw"`
	Quality int `json:"q"`
}

// inEvent is an input event already resolved to screen pixels.
type inEvent struct {
	T string `json:"t"` // m, b, click, w, k, txt
	X int    `json:"x"`
	Y int    `json:"y"`
	B int    `json:"b"`
	D bool   `json:"d"`
	N int    `json:"n"`
	S string `json:"s"`
}

func applyInput(ev inEvent) {
	onDesk(func() {
		switch ev.T {
		case "m":
			inputMove(ev.X, ev.Y)
		case "b":
			inputButton(ev.B, ev.D)
		case "click":
			inputMove(ev.X, ev.Y)
			n := ev.N
			if n < 1 || n > 3 {
				n = 1
			}
			for i := 0; i < n; i++ {
				inputButton(ev.B, true)
				inputButton(ev.B, false)
			}
		case "w":
			inputWheel(ev.Y, ev.X)
		case "k":
			inputKey(ev.B, ev.D)
		case "txt":
			if len(ev.S) <= 2000 {
				inputText(ev.S)
			}
		}
	})
}

// grabber turns the screen into wire messages, skipping frames that did not change.
//
// Message layout: [kind][cursorX u16][cursorY u16][jpeg…]; kind 1 = frame + cursor,
// kind 2 = cursor only. Cursor is 0..65534 across the display, 65535 = elsewhere.
type grabber struct {
	lastHash uint64
	lastGen  int
	lastCur  [2]uint16
	started  bool
	scaled   *image.RGBA
	buf      bytes.Buffer
}

// next returns nil when nothing changed. The slice is only valid until the next call.
func (g *grabber) next(c remoteCfg, gen int) ([]byte, error) {
	var img *image.RGBA
	var b image.Rectangle
	var cx, cy int
	var err error
	onDesk(func() {
		if c.Display < 0 || c.Display >= displayCount() {
			c.Display = 0
		}
		b = displayBounds(c.Display)
		img, err = captureDisplay(c.Display)
		cx, cy = cursorPos()
	})
	if err != nil {
		return nil, err
	}
	if b.Dx() < 2 || b.Dy() < 2 {
		return nil, errors.New("display unavailable")
	}
	cur := [2]uint16{0xFFFF, 0xFFFF}
	if image.Pt(cx, cy).In(b) {
		cur[0] = uint16((cx - b.Min.X) * 65534 / (b.Dx() - 1))
		cur[1] = uint16((cy - b.Min.Y) * 65534 / (b.Dy() - 1))
	}
	head := []byte{1, byte(cur[0] >> 8), byte(cur[0]), byte(cur[1] >> 8), byte(cur[1])}

	h := maphash.Bytes(hashSeed, img.Pix)
	switch {
	case !g.started || h != g.lastHash || gen != g.lastGen:
		g.started, g.lastHash, g.lastGen, g.lastCur = true, h, gen, cur
		src := img
		if c.MaxW >= 320 && img.Bounds().Dx() > c.MaxW {
			dw := c.MaxW
			dh := img.Bounds().Dy() * dw / img.Bounds().Dx()
			if g.scaled == nil || g.scaled.Bounds().Dx() != dw || g.scaled.Bounds().Dy() != dh {
				g.scaled = image.NewRGBA(image.Rect(0, 0, dw, dh))
			}
			draw.ApproxBiLinear.Scale(g.scaled, g.scaled.Bounds(), img, img.Bounds(), draw.Src, nil)
			src = g.scaled
		}
		q := c.Quality
		if q < 20 || q > 95 {
			q = 60
		}
		g.buf.Reset()
		g.buf.Write(head)
		if err := jpeg.Encode(&g.buf, src, &jpeg.Options{Quality: q}); err != nil {
			return nil, err
		}
		return g.buf.Bytes(), nil
	case cur != g.lastCur:
		g.lastCur = cur
		head[0] = 2
		return head, nil
	}
	return nil, nil
}

// source is where a remote session gets frames and sends input: this process
// (normal case) or the lock-screen helper running with system rights.
type source interface {
	next(c remoteCfg, gen int) ([]byte, error)
	input(ev inEvent)
	close()
}

type localSource struct{ g grabber }

func (s *localSource) next(c remoteCfg, gen int) ([]byte, error) { return s.g.next(c, gen) }
func (s *localSource) input(ev inEvent)                          { applyInput(ev) }
func (s *localSource) close()                                    {}
