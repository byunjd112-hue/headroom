package main

import (
	"image"
	"testing"
)

func TestDirtyRect(t *testing.T) {
	const w, h = 200, 100
	a := image.NewRGBA(image.Rect(0, 0, w, h))
	b := image.NewRGBA(image.Rect(0, 0, w, h))
	if r := dirtyRect(a.Pix, b.Pix, w, h, a.Stride); !r.Empty() {
		t.Fatalf("identical frames reported dirty: %v", r)
	}
	// Two separate changes: the box must cover both. Rows are exact; columns
	// are found in 16-pixel probes, so allow that much slack.
	b.Pix[b.PixOffset(37, 20)] = 9
	b.Pix[b.PixOffset(150, 61)+2] = 9
	want := image.Rect(37, 20, 151, 62)
	r := dirtyRect(a.Pix, b.Pix, w, h, a.Stride)
	if !want.In(r) || r.Min.Y != 20 || r.Max.Y != 62 || want.Min.X-r.Min.X >= 16 || r.Max.X-want.Max.X >= 16 {
		t.Fatalf("got %v, want a snug cover of %v", r, want)
	}
	// corners
	c := image.NewRGBA(image.Rect(0, 0, w, h))
	c.Pix[c.PixOffset(0, 0)] = 1
	c.Pix[c.PixOffset(w-1, h-1)] = 1
	if r := dirtyRect(a.Pix, c.Pix, w, h, a.Stride); r != image.Rect(0, 0, w, h) {
		t.Fatalf("corners: got %v", r)
	}
}
