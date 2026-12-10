package main

import (
	"bytes"
	"crypto/tls"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/gorilla/websocket"
)

// fakePhone speaks the same protocol as the Android app: it answers file RPCs
// arriving on /ws/phone and moves bulk data through /api/xfer/{id}.
func fakePhone(t *testing.T, base, token, root string) {
	t.Helper()
	hdr := http.Header{"Authorization": {"Bearer " + token}}
	d := websocket.Dialer{TLSClientConfig: &tls.Config{InsecureSkipVerify: true}}
	ws, _, err := d.Dial("wss"+strings.TrimPrefix(base, "https")+"/ws/phone", hdr)
	if err != nil {
		t.Fatal(err)
	}
	client := &http.Client{Transport: &http.Transport{TLSClientConfig: &tls.Config{InsecureSkipVerify: true}}}
	go func() {
		for {
			_, data, err := ws.ReadMessage()
			if err != nil {
				return
			}
			var req struct {
				ID   string
				Op   string
				Args map[string]any
			}
			_ = json.Unmarshal(data, &req)
			reply := map[string]any{"id": req.ID, "ok": true}
			str := func(k string) string { s, _ := req.Args[k].(string); return s }
			at := func(k string) string { // the real app sends absolute paths it listed earlier
				if p := str(k); filepath.IsAbs(p) {
					return p
				}
				return filepath.Join(root, str(k))
			}
			switch req.Op {
			case "list":
				l, err := listDir(at("path"))
				if err != nil {
					reply["ok"], reply["error"] = false, err.Error()
				}
				reply["data"] = l
			case "send":
				f, err := os.Open(at("path"))
				if err != nil {
					reply["ok"], reply["error"] = false, "파일 없음"
					break
				}
				rq, _ := http.NewRequest("POST", base+"/api/xfer/"+str("xfer"), f)
				rq.Header = hdr.Clone()
				rq.Header.Set("X-Name", url.PathEscape(filepath.Base(str("path"))))
				if st, _ := f.Stat(); st != nil {
					rq.ContentLength = st.Size()
				}
				if resp, err := client.Do(rq); err == nil {
					resp.Body.Close()
				}
				f.Close()
			case "recv":
				rq, _ := http.NewRequest("GET", base+"/api/xfer/"+str("xfer"), nil)
				rq.Header = hdr.Clone()
				resp, err := client.Do(rq)
				if err != nil {
					reply["ok"], reply["error"] = false, err.Error()
					break
				}
				b, _ := io.ReadAll(resp.Body)
				resp.Body.Close()
				_ = os.WriteFile(filepath.Join(root, str("dir"), str("name")), b, 0o644)
				reply["data"] = map[string]string{"name": str("name")}
			default:
				reply["ok"], reply["error"] = false, "unsupported"
			}
			out, _ := json.Marshal(reply)
			_ = ws.WriteMessage(websocket.TextMessage, out)
		}
	}()
	t.Cleanup(func() { ws.Close() })
}

func TestPairingAndPhoneTunnel(t *testing.T) {
	store, err := OpenStore(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	app := &App{store: store, hub: NewHub(), fp: "ab", adminKey: "k", pcName: "pc"}
	dev := httptest.NewTLSServer(app.deviceMux())
	defer dev.Close()
	admin := app.registerPhoneFSForTest()
	adminSrv := httptest.NewServer(admin)
	defer adminSrv.Close()
	hc := dev.Client()

	post := func(path, body string) (int, map[string]string) {
		resp, err := hc.Post(dev.URL+path, "application/json", strings.NewReader(body))
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		out := map[string]string{}
		_ = json.NewDecoder(resp.Body).Decode(&out)
		return resp.StatusCode, out
	}

	if code, _ := post("/api/pair", `{"code":"00000000"}`); code != 403 {
		t.Fatalf("pairing must be closed by default, got %d", code)
	}
	code, _ := store.StartPairing()
	for i := 0; i < pairMaxFails; i++ {
		post("/api/pair", `{"code":"bad"}`)
	}
	if st, _ := post("/api/pair", `{"code":"`+code+`"}`); st != 403 {
		t.Fatalf("code must be burned after %d wrong guesses, got %d", pairMaxFails, st)
	}
	code, _ = store.StartPairing()
	st, out := post("/api/pair", `{"code":"`+code+`","name":"phone"}`)
	if st != 200 || len(out["token"]) != 64 {
		t.Fatalf("pair failed: %d %v", st, out)
	}
	if st, _ := post("/api/pair", `{"code":"`+code+`"}`); st != 403 {
		t.Fatal("pairing code must be single use")
	}

	phoneRoot := t.TempDir()
	_ = os.WriteFile(filepath.Join(phoneRoot, "photo.jpg"), []byte("JPEGDATA"), 0o644)
	fakePhone(t, dev.URL, out["token"], phoneRoot)
	for i := 0; i < 100 && !app.hub.Connected(out["deviceId"]); i++ {
		// wait for the websocket to register
		http.Get(adminSrv.URL + "/noop")
	}

	get := func(path string) (int, []byte, http.Header) {
		resp, err := http.Get(adminSrv.URL + path)
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		b, _ := io.ReadAll(resp.Body)
		return resp.StatusCode, b, resp.Header
	}
	if st, b, _ := get("/api/phone/list?path="); st != 200 || !bytes.Contains(b, []byte("photo.jpg")) {
		t.Fatalf("list via tunnel: %d %s", st, b)
	}
	st2, b, h := get("/api/phone/download?path=photo.jpg")
	if st2 != 200 || string(b) != "JPEGDATA" || !strings.Contains(h.Get("Content-Disposition"), "photo.jpg") {
		t.Fatalf("download via tunnel: %d %q %v", st2, b, h)
	}
	if st, b, _ := get("/api/phone/download?path=missing"); st != 400 {
		t.Fatalf("missing file should fail cleanly: %d %s", st, b)
	}
	resp, err := http.Post(adminSrv.URL+"/api/phone/upload?dir=&name=from-pc.txt", "application/octet-stream", strings.NewReader("hello phone"))
	if err != nil || resp.StatusCode != 200 {
		t.Fatalf("upload via tunnel: %v %v", err, resp)
	}
	resp.Body.Close()
	if got, _ := os.ReadFile(filepath.Join(phoneRoot, "from-pc.txt")); string(got) != "hello phone" {
		t.Fatalf("phone received %q", got)
	}

	// Unpairing must invalidate the token immediately.
	store.Revoke(out["deviceId"])
	rq, _ := http.NewRequest("GET", dev.URL+"/api/whoami", nil)
	rq.Header.Set("Authorization", "Bearer "+out["token"])
	r2, _ := hc.Do(rq)
	if r2.StatusCode != 401 {
		t.Fatalf("revoked token still accepted: %d", r2.StatusCode)
	}
}

func (a *App) registerPhoneFSForTest() http.Handler {
	mux := http.NewServeMux()
	a.registerPhoneFS(mux, "/api/phone", func(h http.HandlerFunc) http.Handler { return h })
	return mux
}
