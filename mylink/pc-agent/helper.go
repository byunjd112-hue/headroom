package main

import (
	"crypto/subtle"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net"
	"os"
	"strings"
	"sync"
	"time"
)

// Lock-screen helper.
//
// Windows shows the lock screen, the sign-in screen and UAC prompts on a
// separate "secure desktop" that ordinary programs can neither see nor type
// into. When the optional MyLinkHelper service is installed, it keeps a copy of
// this program running with system rights inside the user's session
// (`mylink -helper`). That copy can follow whichever desktop is on screen. The
// normal agent stays in charge of pairing, encryption and files, and only asks
// the helper for screen frames and input over a loopback socket guarded by a
// random key.

const helperAddr = "127.0.0.1:8445"

func readHelperKey() string {
	b, err := os.ReadFile(helperKeyPath())
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(b))
}

func writeFrame(w io.Writer, op byte, payload []byte) error {
	hdr := make([]byte, 5, 5+len(payload))
	hdr[0] = op
	binary.BigEndian.PutUint32(hdr[1:], uint32(len(payload)))
	_, err := w.Write(append(hdr, payload...))
	return err
}

func readFrame(r io.Reader) (byte, []byte, error) {
	var hdr [5]byte
	if _, err := io.ReadFull(r, hdr[:]); err != nil {
		return 0, nil, err
	}
	n := binary.BigEndian.Uint32(hdr[1:])
	if n > 64<<20 {
		return 0, nil, errors.New("frame too large")
	}
	buf := make([]byte, n)
	_, err := io.ReadFull(r, buf)
	return hdr[0], buf, err
}

// runHelper is the entry point of `mylink -helper`.
func runHelper() {
	platformInit()
	startDeskThread()
	ln, err := net.Listen("tcp", helperAddr)
	if err != nil {
		log.Fatal(err)
	}
	for {
		c, err := ln.Accept()
		if err != nil {
			return
		}
		go serveHelper(c)
	}
}

func serveHelper(c net.Conn) {
	defer c.Close()
	_ = c.SetDeadline(time.Now().Add(5 * time.Second))
	op, payload, err := readFrame(c)
	key := readHelperKey()
	if err != nil || op != 'A' || key == "" || subtle.ConstantTimeCompare(payload, []byte(key)) != 1 {
		return
	}
	if writeFrame(c, 'K', nil) != nil {
		return
	}
	_ = c.SetDeadline(time.Time{})
	var g grabber
	for {
		op, payload, err := readFrame(c)
		if err != nil {
			return
		}
		switch op {
		case 'F':
			var rq struct {
				Cfg remoteCfg `json:"cfg"`
				Gen int       `json:"gen"`
			}
			if json.Unmarshal(payload, &rq) != nil {
				return
			}
			msg, err := g.next(rq.Cfg, rq.Gen)
			if err != nil {
				err = writeFrame(c, 'E', []byte(err.Error()))
			} else {
				err = writeFrame(c, 'F', msg)
			}
			if err != nil {
				return
			}
		case 'I':
			var ev inEvent
			if json.Unmarshal(payload, &ev) == nil {
				applyInput(ev)
			}
		}
	}
}

type helperSource struct {
	c  net.Conn
	mu sync.Mutex // serialises writes: frames loop and input come from different goroutines
}

// dialHelper returns nil when no helper is installed or it does not answer.
func dialHelper() *helperSource {
	key := readHelperKey()
	if key == "" {
		return nil
	}
	c, err := net.DialTimeout("tcp", helperAddr, 400*time.Millisecond)
	if err != nil {
		return nil
	}
	_ = c.SetDeadline(time.Now().Add(2 * time.Second))
	if writeFrame(c, 'A', []byte(key)) != nil {
		c.Close()
		return nil
	}
	if op, _, err := readFrame(c); err != nil || op != 'K' {
		c.Close()
		return nil
	}
	_ = c.SetDeadline(time.Time{})
	return &helperSource{c: c}
}

func helperActive() bool {
	if s := dialHelper(); s != nil {
		s.close()
		return true
	}
	return false
}

func (s *helperSource) next(c remoteCfg, gen int) ([]byte, error) {
	rq, _ := json.Marshal(map[string]any{"cfg": c, "gen": gen})
	s.mu.Lock()
	_ = s.c.SetWriteDeadline(time.Now().Add(3 * time.Second))
	err := writeFrame(s.c, 'F', rq)
	s.mu.Unlock()
	if err != nil {
		return nil, err
	}
	_ = s.c.SetReadDeadline(time.Now().Add(5 * time.Second))
	op, payload, err := readFrame(s.c)
	if err != nil {
		return nil, err
	}
	if op != 'F' {
		return nil, errors.New(string(payload))
	}
	if len(payload) == 0 {
		return nil, nil
	}
	return payload, nil
}

func (s *helperSource) input(ev inEvent) {
	b, _ := json.Marshal(ev)
	s.mu.Lock()
	_ = s.c.SetWriteDeadline(time.Now().Add(3 * time.Second))
	_ = writeFrame(s.c, 'I', b)
	s.mu.Unlock()
}

func (s *helperSource) close() { s.c.Close() }
