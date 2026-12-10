package main

import (
	"crypto/subtle"
	"embed"
	"fmt"
	"io/fs"
	"net"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"

	"github.com/gorilla/websocket"
	qrcode "github.com/skip2/go-qrcode"
)

//go:embed web
var webFS embed.FS

type App struct {
	store     *Store
	hub       *Hub
	fp        string
	port      int
	adminPort int
	adminKey  string
	pcName    string
	claude    *Collector
}

// sameOrigin rejects cross-site requests from browsers. Native clients (the
// Android app's HTTP stack) send no Origin header and authenticate by token.
func sameOrigin(r *http.Request) bool {
	o := r.Header.Get("Origin")
	if o == "" {
		return true
	}
	u, err := url.Parse(o)
	return err == nil && u.Host == r.Host
}

var upgrader = websocket.Upgrader{
	ReadBufferSize:  8 << 10,
	WriteBufferSize: 64 << 10,
	CheckOrigin:     sameOrigin,
}

func secure(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h := w.Header()
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("X-Frame-Options", "DENY")
		h.Set("Referrer-Policy", "no-referrer")
		h.Set("Cache-Control", "no-store")
		h.Set("Content-Security-Policy", "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self' wss: ws:; frame-ancestors 'none'")
		if !sameOrigin(r) {
			httpErr(w, 403, "허용되지 않은 출처입니다")
			return
		}
		next.ServeHTTP(w, r)
	})
}

func static() http.Handler {
	sub, _ := fs.Sub(webFS, "web")
	return http.FileServer(http.FS(sub))
}

func bearer(r *http.Request) string {
	if h := r.Header.Get("Authorization"); strings.HasPrefix(h, "Bearer ") {
		return strings.TrimPrefix(h, "Bearer ")
	}
	if c, err := r.Cookie("mylink_token"); err == nil {
		return c.Value
	}
	return ""
}

// ---------- phone-facing server (TLS, token auth) ----------

type devHandler func(http.ResponseWriter, *http.Request, *Device)

func (a *App) dev(h devHandler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		d := a.store.Auth(bearer(r))
		if d == nil {
			httpErr(w, 401, "인증되지 않은 기기입니다")
			return
		}
		h(w, r, d)
	})
}

func (a *App) deviceMux() http.Handler {
	mux := http.NewServeMux()
	mux.Handle("/", static())

	mux.HandleFunc("POST /api/pair", func(w http.ResponseWriter, r *http.Request) {
		var in struct{ Code, Name string }
		if readJSON(r, &in) != nil {
			httpErr(w, 400, "잘못된 요청입니다")
			return
		}
		d, tok, err := a.store.Pair(in.Code, in.Name)
		if err != nil {
			time.Sleep(700 * time.Millisecond) // slow down guessing
			httpErr(w, 403, err.Error())
			return
		}
		fmt.Printf("  ✔ 새 기기 연결됨: %s (%s)\n", d.Name, r.RemoteAddr)
		writeJSON(w, map[string]string{"token": tok, "deviceId": d.ID, "pcName": a.pcName})
	})

	mux.Handle("GET /api/whoami", a.dev(func(w http.ResponseWriter, r *http.Request, d *Device) {
		// The phone refreshes its saved address list from here, so a new
		// Tailscale address or a changed Wi-Fi address is picked up without re-pairing.
		hosts := []string{}
		for _, h := range localIPs() {
			hosts = append(hosts, h["ip"])
		}
		writeJSON(w, map[string]any{"role": "device", "name": d.Name, "pcName": a.pcName, "control": a.store.AllowControl(), "hosts": hosts})
	}))
	registerLocalFS(mux, "/api/fs", func(h http.HandlerFunc) http.Handler {
		return a.dev(func(w http.ResponseWriter, r *http.Request, _ *Device) { h(w, r) })
	})
	mux.Handle("GET /ws/remote", a.dev(a.handleRemote))
	mux.Handle("GET /ws/phone", a.dev(a.handlePhoneWS))
	mux.Handle("/api/xfer/{id}", a.dev(a.handleXfer))
	return secure(mux)
}

// ---------- PC-local admin server (loopback only) ----------

func (a *App) admin(h http.HandlerFunc) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		c, err := r.Cookie("mylink_admin")
		if err != nil || subtle.ConstantTimeCompare([]byte(c.Value), []byte(a.adminKey)) != 1 {
			httpErr(w, 401, "PC 프로그램 창에 표시된 주소로 다시 열어 주세요")
			return
		}
		h(w, r)
	})
}

func localIPs() []map[string]string {
	var out []map[string]string
	_, tailnet, _ := net.ParseCIDR("100.64.0.0/10")
	ifs, _ := net.Interfaces()
	for _, in := range ifs {
		if in.Flags&net.FlagUp == 0 || in.Flags&net.FlagLoopback != 0 {
			continue
		}
		addrs, _ := in.Addrs()
		for _, ad := range addrs {
			ipn, ok := ad.(*net.IPNet)
			if !ok || ipn.IP.To4() == nil || ipn.IP.IsLinkLocalUnicast() {
				continue
			}
			kind := "같은 Wi-Fi"
			if tailnet.Contains(ipn.IP) {
				kind = "어디서든 (Tailscale)"
			}
			out = append(out, map[string]string{"ip": ipn.IP.String(), "kind": kind})
		}
	}
	return out
}

func (a *App) pairURL(code string) string {
	var hosts []string
	for _, h := range localIPs() {
		hosts = append(hosts, h["ip"])
	}
	q := url.Values{}
	q.Set("h", strings.Join(hosts, ","))
	q.Set("p", fmt.Sprint(a.port))
	q.Set("fp", a.fp)
	q.Set("c", code)
	return "mylink://pair?" + q.Encode()
}

func (a *App) adminMux() http.Handler {
	mux := http.NewServeMux()
	files := static()
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		// First visit carries the per-run key from the console link; swap it for a cookie.
		if k := r.URL.Query().Get("k"); k != "" {
			if subtle.ConstantTimeCompare([]byte(k), []byte(a.adminKey)) == 1 {
				http.SetCookie(w, &http.Cookie{Name: "mylink_admin", Value: a.adminKey, Path: "/", HttpOnly: true, SameSite: http.SameSiteStrictMode})
			}
			http.Redirect(w, r, "/", http.StatusSeeOther)
			return
		}
		files.ServeHTTP(w, r)
	})

	mux.Handle("GET /api/whoami", a.admin(func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, map[string]any{"role": "admin", "pcName": a.pcName})
	}))
	mux.Handle("GET /api/admin/status", a.admin(func(w http.ResponseWriter, r *http.Request) {
		type dv struct {
			ID        string `json:"id"`
			Name      string `json:"name"`
			LastSeen  int64  `json:"lastSeen"`
			Connected bool   `json:"connected"`
		}
		devs := []dv{}
		for _, d := range a.store.Devices() {
			devs = append(devs, dv{d.ID, d.Name, d.LastSeen.Unix(), a.hub.Connected(d.ID)})
		}
		code, exp, active := a.store.PairingState()
		st := map[string]any{
			"pcName": a.pcName, "port": a.port, "hosts": localIPs(), "fp": a.fp,
			"devices": devs, "allowControl": a.store.AllowControl(), "pairing": active,
			"helper": map[string]bool{"supported": helperSupported(), "active": helperActive()},
		}
		if active {
			st["code"] = code
			st["expires"] = exp.Unix()
		}
		writeJSON(w, st)
	}))
	mux.Handle("POST /api/admin/pair/start", a.admin(func(w http.ResponseWriter, r *http.Request) {
		a.store.StartPairing()
		writeJSON(w, map[string]bool{"ok": true})
	}))
	mux.Handle("POST /api/admin/pair/stop", a.admin(func(w http.ResponseWriter, r *http.Request) {
		a.store.StopPairing()
		writeJSON(w, map[string]bool{"ok": true})
	}))
	mux.Handle("GET /api/admin/pair/qr.png", a.admin(func(w http.ResponseWriter, r *http.Request) {
		code, _, active := a.store.PairingState()
		if !active {
			http.NotFound(w, r)
			return
		}
		png, err := qrcode.Encode(a.pairURL(code), qrcode.Medium, 520)
		if err != nil {
			httpErr(w, 500, err.Error())
			return
		}
		w.Header().Set("Content-Type", "image/png")
		_, _ = w.Write(png)
	}))
	mux.Handle("POST /api/admin/device/revoke", a.admin(func(w http.ResponseWriter, r *http.Request) {
		var in struct{ ID string }
		if readJSON(r, &in) != nil || !a.store.Revoke(in.ID) {
			httpErr(w, 400, "기기를 찾을 수 없습니다")
			return
		}
		a.hub.Drop(in.ID)
		writeJSON(w, map[string]bool{"ok": true})
	}))
	mux.Handle("POST /api/admin/control", a.admin(func(w http.ResponseWriter, r *http.Request) {
		var in struct{ Allow bool }
		if readJSON(r, &in) != nil {
			httpErr(w, 400, "잘못된 요청입니다")
			return
		}
		a.store.SetAllowControl(in.Allow)
		writeJSON(w, map[string]bool{"ok": true})
	}))
	mux.Handle("POST /api/admin/helper", a.admin(func(w http.ResponseWriter, r *http.Request) {
		var in struct{ Install bool }
		if readJSON(r, &in) != nil {
			httpErr(w, 400, "잘못된 요청입니다")
			return
		}
		if err := setHelperInstalled(in.Install); err != nil {
			httpErr(w, 500, err.Error())
			return
		}
		writeJSON(w, map[string]bool{"ok": true})
	}))
	mux.Handle("GET /api/admin/claude", a.admin(func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, a.claude.Status())
	}))
	mux.Handle("POST /api/admin/claude/sync", a.admin(func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, map[string]bool{"ok": true, "started": a.claude.Start()})
	}))
	mux.Handle("POST /api/admin/claude/auto", a.admin(func(w http.ResponseWriter, r *http.Request) {
		var in struct{ On bool }
		if readJSON(r, &in) != nil {
			httpErr(w, 400, "잘못된 요청입니다")
			return
		}
		a.claude.SetAuto(in.On)
		writeJSON(w, map[string]bool{"ok": true})
	}))
	mux.Handle("POST /api/admin/claude/open", a.admin(func(w http.ResponseWriter, r *http.Request) {
		_ = os.MkdirAll(a.claude.base, 0o755)
		openFolder(a.claude.base)
		writeJSON(w, map[string]bool{"ok": true})
	}))
	a.registerPhoneFS(mux, "/api/phone", func(h http.HandlerFunc) http.Handler { return a.admin(h) })

	// Loopback only, and only when addressed as loopback: blocks DNS-rebinding
	// pages from reaching the admin API through the user's own browser.
	allowed := map[string]bool{
		fmt.Sprintf("127.0.0.1:%d", a.adminPort): true,
		fmt.Sprintf("localhost:%d", a.adminPort): true,
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !allowed[r.Host] {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}
		secure(mux).ServeHTTP(w, r)
	})
}

func hostName() string {
	if h, err := os.Hostname(); err == nil && h != "" {
		return h
	}
	return "내 PC"
}
