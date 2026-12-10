// MyLink PC agent: lets one paired phone view and control this PC, manage its
// files, and exposes the phone's files back to this PC.
package main

import (
	"crypto/tls"
	"flag"
	"fmt"
	"log"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"time"
)

func main() {
	port := flag.Int("port", 8443, "폰이 접속하는 포트 (HTTPS)")
	adminPort := flag.Int("admin-port", 8444, "이 PC에서만 열리는 관리 화면 포트")
	dataDir := flag.String("data", "", "설정 저장 폴더 (기본: 사용자 설정 폴더/MyLink)")
	noBrowser := flag.Bool("no-browser", false, "시작할 때 관리 화면을 자동으로 열지 않음")
	helper := flag.Bool("helper", false, "(내부용) 잠금 화면 도우미로 실행")
	service := flag.Bool("service", false, "(내부용) Windows 서비스로 실행")
	install := flag.Bool("install-service", false, "(내부용) 잠금 화면 도우미 서비스 설치")
	uninstall := flag.Bool("uninstall-service", false, "(내부용) 잠금 화면 도우미 서비스 제거")
	flag.Parse()

	if *helper {
		runHelper()
		return
	}
	if runSpecial(*service, *install, *uninstall) {
		return
	}

	platformInit()

	dir := *dataDir
	if dir == "" {
		base, err := os.UserConfigDir()
		if err != nil {
			log.Fatal(err)
		}
		dir = filepath.Join(base, "MyLink")
	}
	store, err := OpenStore(dir)
	if err != nil {
		log.Fatal(err)
	}
	cert, fp, err := store.LoadOrCreateCert()
	if err != nil {
		log.Fatal("인증서 생성 실패: ", err)
	}

	app := &App{store: store, hub: NewHub(), fp: fp, port: *port, adminPort: *adminPort, adminKey: randHex(24), pcName: hostName()}
	app.claude = NewCollector(app, claudeBaseDir())

	devLn, err := tls.Listen("tcp", fmt.Sprintf(":%d", *port), &tls.Config{
		Certificates: []tls.Certificate{cert},
		MinVersion:   tls.VersionTLS13,
	})
	urlFile := filepath.Join(dir, "admin-url.txt")
	if err != nil {
		// Already running (for example started automatically at sign-in):
		// just bring up the running copy's admin page instead of failing.
		if u, rerr := os.ReadFile(urlFile); rerr == nil && len(u) > 0 {
			fmt.Println("MyLink가 이미 실행 중입니다. 관리 화면을 엽니다.")
			openBrowser(string(u))
			return
		}
		log.Fatalf("포트 %d을(를) 열 수 없습니다 (이미 실행 중인가요?): %v", *port, err)
	}
	adminLn, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", *adminPort))
	if err != nil {
		log.Fatalf("관리 포트 %d을(를) 열 수 없습니다: %v", *adminPort, err)
	}

	adminURL := fmt.Sprintf("http://127.0.0.1:%d/?k=%s", *adminPort, app.adminKey)
	_ = os.WriteFile(urlFile, []byte(adminURL), 0o600)
	fmt.Println("────────────────────────────────────────────")
	fmt.Println(" MyLink PC 프로그램이 실행 중입니다")
	fmt.Println("────────────────────────────────────────────")
	fmt.Println(" 관리 화면 (이 PC에서만 열림):")
	fmt.Println("   " + adminURL)
	for _, h := range localIPs() {
		fmt.Printf(" 폰 접속 주소: %s:%d  [%s]\n", h["ip"], *port, h["kind"])
	}
	fmt.Printf(" 보안 지문: %s…\n", fp[:16])
	fmt.Printf(" 연결된 기기: %d대\n", len(store.Devices()))
	fmt.Println(" 이 창을 닫으면 연결이 종료됩니다.")
	fmt.Println("────────────────────────────────────────────")

	if !*noBrowser {
		openBrowser(adminURL)
	}

	// No write timeout: large file transfers and screen streams are long-lived.
	devSrv := &http.Server{Handler: app.deviceMux(), ReadHeaderTimeout: 10 * time.Second, ErrorLog: log.New(discard{}, "", 0)}
	adminSrv := &http.Server{Handler: app.adminMux(), ReadHeaderTimeout: 10 * time.Second}
	go func() { log.Fatal(adminSrv.Serve(adminLn)) }()
	go app.claude.AutoLoop()
	log.Fatal(devSrv.Serve(devLn))
}

// discard silences per-connection TLS handshake noise (port scanners, probes).
type discard struct{}

func (discard) Write(p []byte) (int, error) { return len(p), nil }
