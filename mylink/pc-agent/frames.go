package main

import (
	"bytes"
	"errors"
	"image"
	"image/jpeg"
	"runtime"
	"sync"

	"golang.org/x/image/draw"
)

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

// grabber turns the screen into wire messages. After the first full frame it
// only sends the rectangle that actually changed, which is what keeps pointer
// movement and typing responsive: a hover highlight or a typed letter costs a
// few kilobytes instead of a whole screen.
//
// Message layout (all share a 5-byte head: [kind][cursorX u16][cursorY u16]):
//
//	kind 1: head + jpeg                      full frame
//	kind 2: head                             cursor moved, picture unchanged
//	kind 3: head + [x u16][y u16] + jpeg     changed rectangle, drawn at x,y
//
// Cursor is 0..65534 across the display, 65535 = elsewhere.
type grabber struct {
	prev     []byte // last captured frame at native resolution
	prevW    int
	prevH    int
	lastGen  int
	lastMaxW int
	lastCur  [2]uint16
	started  bool
	scaled   *image.RGBA
	buf      bytes.Buffer
}

// dirtyRect returns the bounding box of pixels that differ between two frames
// of identical geometry, or an empty rectangle.
func dirtyRect(a, b []byte, w, h, stride int) image.Rectangle {
	y0, y1 := -1, -1
	for y := 0; y < h; y++ {
		o := y * stride
		if !bytes.Equal(a[o:o+w*4], b[o:o+w*4]) {
			if y0 < 0 {
				y0 = y
			}
			y1 = y
		}
	}
	if y0 < 0 {
		return image.Rectangle{}
	}
	x0, x1 := w, -1 // x1 inclusive
	const step = 16 // pixels per probe
	for y := y0; y <= y1; y++ {
		o := y * stride
		// left edge: only look left of what we already know is dirty
		if x0 > 0 && !bytes.Equal(a[o:o+x0*4], b[o:o+x0*4]) {
			for x := 0; x < x0; x += step {
				e := x + step
				if e > x0 {
					e = x0
				}
				if !bytes.Equal(a[o+x*4:o+e*4], b[o+x*4:o+e*4]) {
					x0 = x
					break
				}
			}
		}
		// right edge
		if x1 < w-1 && !bytes.Equal(a[o+(x1+1)*4:o+w*4], b[o+(x1+1)*4:o+w*4]) {
			for x := w; x > x1+1; x -= step {
				s := x - step
				if s < x1+1 {
					s = x1 + 1
				}
				if !bytes.Equal(a[o+s*4:o+x*4], b[o+s*4:o+x*4]) {
					x1 = x - 1
					break
				}
			}
		}
	}
	if x1 < x0 {
		return image.Rectangle{}
	}
	return image.Rect(x0, y0, x1+1, y1+1)
}

// scaleInto resamples src[sr] into dst[dr], splitting the work across CPU cores.
func scaleInto(dst *image.RGBA, dr image.Rectangle, src *image.RGBA, sr image.Rectangle) {
	n := runtime.NumCPU()
	if n > 8 {
		n = 8
	}
	if n < 2 || dr.Dy() < 96 {
		draw.ApproxBiLinear.Scale(dst, dr, src, sr, draw.Src, nil)
		return
	}
	var wg sync.WaitGroup
	for i := 0; i < n; i++ {
		dy0 := dr.Min.Y + dr.Dy()*i/n
		dy1 := dr.Min.Y + dr.Dy()*(i+1)/n
		sy0 := sr.Min.Y + sr.Dy()*i/n
		sy1 := sr.Min.Y + sr.Dy()*(i+1)/n
		if dy1 <= dy0 || sy1 <= sy0 {
			continue
		}
		wg.Add(1)
		go func() {
			defer wg.Done()
			draw.ApproxBiLinear.Scale(dst, image.Rect(dr.Min.X, dy0, dr.Max.X, dy1), src, image.Rect(sr.Min.X, sy0, sr.Max.X, sy1), draw.Src, nil)
		}()
	}
	wg.Wait()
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
	W, H := img.Bounds().Dx(), img.Bounds().Dy()
	if b.Dx() < 2 || b.Dy() < 2 || W < 2 || H < 2 {
		return nil, errors.New("display unavailable")
	}
	cur := [2]uint16{0xFFFF, 0xFFFF}
	if image.Pt(cx, cy).In(b) {
		cur[0] = uint16((cx - b.Min.X) * 65534 / (b.Dx() - 1))
		cur[1] = uint16((cy - b.Min.Y) * 65534 / (b.Dy() - 1))
	}
	head := []byte{1, byte(cur[0] >> 8), byte(cur[0]), byte(cur[1] >> 8), byte(cur[1])}

	full := !g.started || gen != g.lastGen || c.MaxW != g.lastMaxW || W != g.prevW || H != g.prevH || len(g.prev) != len(img.Pix)
	var dirty image.Rectangle
	if !full {
		dirty = dirtyRect(g.prev, img.Pix, W, H, img.Stride)
		if dirty.Empty() {
			if cur != g.lastCur {
				g.lastCur = cur
				head[0] = 2
				return head, nil
			}
			return nil, nil
		}
		if dirty.Dx()*dirty.Dy() > W*H*6/10 {
			full = true // most of the screen changed: one full frame is cheaper
		}
	}
	if len(g.prev) != len(img.Pix) {
		g.prev = make([]byte, len(img.Pix))
	}
	copy(g.prev, img.Pix)
	g.started, g.lastGen, g.lastMaxW, g.lastCur, g.prevW, g.prevH = true, gen, c.MaxW, cur, W, H

	// Output geometry.
	dw, dh := W, H
	if c.MaxW >= 320 && W > c.MaxW {
		dw = c.MaxW
		dh = H * dw / W
	}
	out := img
	if dw != W {
		if g.scaled == nil || g.scaled.Bounds().Dx() != dw || g.scaled.Bounds().Dy() != dh {
			g.scaled = image.NewRGBA(image.Rect(0, 0, dw, dh))
			full = true
		}
		out = g.scaled
	}
	q := c.Quality
	if q < 20 || q > 95 {
		q = 60
	}

	g.buf.Reset()
	if full {
		if out != img {
			scaleInto(out, out.Bounds(), img, img.Bounds())
		}
		g.buf.Write(head)
		if err := jpeg.Encode(&g.buf, out, &jpeg.Options{Quality: q}); err != nil {
			return nil, err
		}
		return g.buf.Bytes(), nil
	}

	// Changed rectangle in output pixels, grown to the JPEG block grid so the
	// patch edges do not show.
	dr := image.Rect(dirty.Min.X*dw/W, dirty.Min.Y*dh/H, (dirty.Max.X*dw+W-1)/W, (dirty.Max.Y*dh+H-1)/H)
	dr = image.Rect((dr.Min.X-2)&^7, (dr.Min.Y-2)&^7, (dr.Max.X+2+7)&^7, (dr.Max.Y+2+7)&^7).Intersect(image.Rect(0, 0, dw, dh))
	if out != img {
		sr := image.Rect(dr.Min.X*W/dw, dr.Min.Y*H/dh, (dr.Max.X*W+dw-1)/dw, (dr.Max.Y*H+dh-1)/dh).Intersect(img.Bounds())
		scaleInto(out, dr, img, sr)
	}
	head[0] = 3
	g.buf.Write(head)
	g.buf.Write([]byte{byte(dr.Min.X >> 8), byte(dr.Min.X), byte(dr.Min.Y >> 8), byte(dr.Min.Y)})
	if err := jpeg.Encode(&g.buf, out.SubImage(dr), &jpeg.Options{Quality: q}); err != nil {
		return nil, err
	}
	return g.buf.Bytes(), nil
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
