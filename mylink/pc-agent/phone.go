package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"path"
	"strconv"
	"sync"
	"time"

	"github.com/gorilla/websocket"
)

// The phone never accepts inbound connections. Its app keeps one outbound
// WebSocket open to the PC; the PC sends file requests down that channel and
// bulk data moves over ordinary HTTPS requests that the phone initiates.

type rpcResp struct {
	ID    string          `json:"id"`
	OK    bool            `json:"ok"`
	Data  json.RawMessage `json:"data"`
	Error string          `json:"error"`
}

type phoneConn struct {
	dev     *Device
	ws      *websocket.Conn
	wmu     sync.Mutex
	pmu     sync.Mutex
	pending map[string]chan rpcResp
	closed  chan struct{}
}

type xfer struct {
	devID string
	kind  string // "send": phone -> PC, "recv": PC -> phone
	ready chan *http.Request
	done  chan struct{}
	body  io.Reader
	size  int64
}

type Hub struct {
	mu     sync.Mutex
	phones map[string]*phoneConn
	xfers  map[string]*xfer
}

func NewHub() *Hub {
	return &Hub{phones: map[string]*phoneConn{}, xfers: map[string]*xfer{}}
}

func (h *Hub) Connected(id string) bool {
	h.mu.Lock()
	defer h.mu.Unlock()
	return h.phones[id] != nil
}

func (h *Hub) Drop(id string) {
	h.mu.Lock()
	pc := h.phones[id]
	h.mu.Unlock()
	if pc != nil {
		pc.ws.Close()
	}
}

func (h *Hub) get(id string) (*phoneConn, error) {
	h.mu.Lock()
	defer h.mu.Unlock()
	if id != "" {
		if pc := h.phones[id]; pc != nil {
			return pc, nil
		}
		return nil, errors.New("폰이 연결되어 있지 않습니다. 폰 앱에서 'PC에서 내 폰 파일 사용'을 켜 주세요")
	}
	for _, pc := range h.phones {
		return pc, nil
	}
	return nil, errors.New("연결된 폰이 없습니다. 폰 앱에서 'PC에서 내 폰 파일 사용'을 켜 주세요")
}

func (pc *phoneConn) call(ctx context.Context, op string, args any) (json.RawMessage, error) {
	id := randHex(8)
	ch := make(chan rpcResp, 1)
	pc.pmu.Lock()
	pc.pending[id] = ch
	pc.pmu.Unlock()
	defer func() {
		pc.pmu.Lock()
		delete(pc.pending, id)
		pc.pmu.Unlock()
	}()
	msg, _ := json.Marshal(map[string]any{"id": id, "op": op, "args": args})
	pc.wmu.Lock()
	_ = pc.ws.SetWriteDeadline(time.Now().Add(10 * time.Second))
	err := pc.ws.WriteMessage(websocket.TextMessage, msg)
	pc.wmu.Unlock()
	if err != nil {
		return nil, errors.New("폰과의 연결이 끊어졌습니다")
	}
	select {
	case resp := <-ch:
		if !resp.OK {
			if resp.Error == "" {
				resp.Error = "폰에서 요청을 처리하지 못했습니다"
			}
			return nil, errors.New(resp.Error)
		}
		return resp.Data, nil
	case <-pc.closed:
		return nil, errors.New("폰과의 연결이 끊어졌습니다")
	case <-ctx.Done():
		return nil, errors.New("폰이 응답하지 않습니다")
	}
}

func (a *App) handlePhoneWS(w http.ResponseWriter, r *http.Request, dev *Device) {
	ws, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		return
	}
	pc := &phoneConn{dev: dev, ws: ws, pending: map[string]chan rpcResp{}, closed: make(chan struct{})}
	h := a.hub
	h.mu.Lock()
	if old := h.phones[dev.ID]; old != nil {
		old.ws.Close()
	}
	h.phones[dev.ID] = pc
	h.mu.Unlock()

	defer func() {
		close(pc.closed)
		ws.Close()
		h.mu.Lock()
		if h.phones[dev.ID] == pc {
			delete(h.phones, dev.ID)
		}
		h.mu.Unlock()
	}()

	ws.SetReadLimit(64 << 20)
	_ = ws.SetReadDeadline(time.Now().Add(70 * time.Second))
	ws.SetPongHandler(func(string) error {
		return ws.SetReadDeadline(time.Now().Add(70 * time.Second))
	})
	go func() {
		t := time.NewTicker(25 * time.Second)
		defer t.Stop()
		for {
			select {
			case <-pc.closed:
				return
			case <-t.C:
				if !a.store.Valid(dev.ID) {
					ws.Close()
					return
				}
				pc.wmu.Lock()
				err := ws.WriteControl(websocket.PingMessage, nil, time.Now().Add(5*time.Second))
				pc.wmu.Unlock()
				if err != nil {
					ws.Close()
					return
				}
			}
		}
	}()
	for {
		_, data, err := ws.ReadMessage()
		if err != nil {
			return
		}
		_ = ws.SetReadDeadline(time.Now().Add(70 * time.Second))
		var resp rpcResp
		if json.Unmarshal(data, &resp) != nil || resp.ID == "" {
			continue
		}
		pc.pmu.Lock()
		ch := pc.pending[resp.ID]
		pc.pmu.Unlock()
		if ch != nil {
			ch <- resp
		}
	}
}

func (h *Hub) newXfer(x *xfer) (string, func()) {
	id := randHex(16)
	x.ready = make(chan *http.Request, 1)
	x.done = make(chan struct{})
	h.mu.Lock()
	h.xfers[id] = x
	h.mu.Unlock()
	return id, func() {
		h.mu.Lock()
		delete(h.xfers, id)
		h.mu.Unlock()
	}
}

// handleXfer is the phone-facing end of a bulk transfer.
func (a *App) handleXfer(w http.ResponseWriter, r *http.Request, dev *Device) {
	a.hub.mu.Lock()
	x := a.hub.xfers[r.PathValue("id")]
	a.hub.mu.Unlock()
	if x == nil || x.devID != dev.ID {
		httpErr(w, 404, "전송을 찾을 수 없습니다")
		return
	}
	switch {
	case r.Method == http.MethodPost && x.kind == "send":
		select {
		case x.ready <- r:
		default:
			httpErr(w, 409, "이미 진행 중인 전송입니다")
			return
		}
		select {
		case <-x.done:
		case <-r.Context().Done():
		}
		writeJSON(w, map[string]bool{"ok": true})
	case r.Method == http.MethodGet && x.kind == "recv":
		select {
		case x.ready <- r:
		default:
			httpErr(w, 409, "이미 진행 중인 전송입니다")
			return
		}
		if x.size >= 0 {
			w.Header().Set("Content-Length", strconv.FormatInt(x.size, 10))
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		_, _ = io.Copy(w, x.body)
	default:
		httpErr(w, 405, "잘못된 전송 방향입니다")
	}
}

// registerPhoneFS mounts the phone's files under prefix with the same HTTP
// shape as registerLocalFS, so the browser UI is identical for both sides.
func (a *App) registerPhoneFS(mux *http.ServeMux, prefix string, wrap func(http.HandlerFunc) http.Handler) {
	phone := func(w http.ResponseWriter, r *http.Request) *phoneConn {
		pc, err := a.hub.get(r.URL.Query().Get("device"))
		if err != nil {
			httpErr(w, 503, err.Error())
			return nil
		}
		return pc
	}
	relay := func(w http.ResponseWriter, r *http.Request, op string, args any, timeout time.Duration) {
		pc := phone(w, r)
		if pc == nil {
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), timeout)
		defer cancel()
		data, err := pc.call(ctx, op, args)
		if err != nil {
			httpErr(w, 400, err.Error())
			return
		}
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		if len(data) == 0 {
			data = []byte(`{"ok":true}`)
		}
		_, _ = w.Write(data)
	}

	mux.Handle("GET "+prefix+"/list", wrap(func(w http.ResponseWriter, r *http.Request) {
		relay(w, r, "list", map[string]string{"path": r.URL.Query().Get("path")}, 30*time.Second)
	}))
	for _, op := range []string{"mkdir", "rename", "move", "copy", "delete"} {
		mux.Handle("POST "+prefix+"/"+op, wrap(func(w http.ResponseWriter, r *http.Request) {
			var args json.RawMessage
			if readJSON(r, &args) != nil {
				httpErr(w, 400, "잘못된 요청입니다")
				return
			}
			relay(w, r, op, args, 15*time.Minute)
		}))
	}

	mux.Handle("GET "+prefix+"/download", wrap(func(w http.ResponseWriter, r *http.Request) {
		pc := phone(w, r)
		if pc == nil {
			return
		}
		p := r.URL.Query().Get("path")
		started := false
		err := a.phoneSend(r.Context(), pc, p, func(req *http.Request, name string) error {
			started = true
			if req.ContentLength >= 0 {
				w.Header().Set("Content-Length", strconv.FormatInt(req.ContentLength, 10))
			}
			w.Header().Set("Content-Type", "application/octet-stream")
			if r.URL.Query().Get("inline") == "" {
				attachmentHeader(w, name)
			}
			_, _ = io.Copy(w, req.Body)
			return nil
		})
		if err != nil && !started && r.Context().Err() == nil {
			code := 400
			if errors.Is(err, errPhoneSilent) {
				code = 504
			}
			httpErr(w, code, err.Error())
		}
	}))

	mux.Handle("POST "+prefix+"/upload", wrap(func(w http.ResponseWriter, r *http.Request) {
		pc := phone(w, r)
		if pc == nil {
			return
		}
		q := r.URL.Query()
		if !validName(q.Get("name")) {
			httpErr(w, 400, "파일 이름이 올바르지 않습니다")
			return
		}
		x := &xfer{devID: pc.dev.ID, kind: "recv", body: r.Body, size: r.ContentLength}
		id, release := a.hub.newXfer(x)
		defer release()
		ctx, cancel := context.WithTimeout(r.Context(), 12*time.Hour)
		defer cancel()
		data, err := pc.call(ctx, "recv", map[string]any{"dir": q.Get("dir"), "name": q.Get("name"), "size": r.ContentLength, "xfer": id})
		if err != nil {
			httpErr(w, 400, err.Error())
			return
		}
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		_, _ = w.Write(data)
	}))
}

var errPhoneSilent = errors.New("폰이 응답하지 않습니다")

// phoneSend asks the phone to upload one file and hands the incoming request
// (and the file's name) to sink. It returns once sink has finished.
func (a *App) phoneSend(ctx context.Context, pc *phoneConn, p string, sink func(req *http.Request, name string) error) error {
	x := &xfer{devID: pc.dev.ID, kind: "send"}
	id, release := a.hub.newXfer(x)
	defer release()
	defer close(x.done)

	rpcErr := make(chan error, 1)
	go func() {
		_, err := pc.call(ctx, "send", map[string]string{"path": p, "xfer": id})
		rpcErr <- err
	}()
	for {
		select {
		case req := <-x.ready:
			name := path.Base(p)
			if n, err := url.PathUnescape(req.Header.Get("X-Name")); err == nil && validName(n) {
				name = n
			}
			return sink(req, name)
		case err := <-rpcErr:
			if err != nil {
				return err
			}
			rpcErr = nil // success reply raced ahead of the upload; keep waiting for the body
		case <-time.After(30 * time.Second):
			return errPhoneSilent
		case <-ctx.Done():
			return ctx.Err()
		}
	}
}
