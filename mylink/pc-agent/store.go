package main

import (
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"math/big"
	"os"
	"path/filepath"
	"sync"
	"time"
)

// Device is a paired phone. Only the SHA-256 of its token is kept on disk,
// so a stolen state file cannot be replayed against the agent.
type Device struct {
	ID        string    `json:"id"`
	Name      string    `json:"name"`
	TokenHash string    `json:"tokenHash"`
	Created   time.Time `json:"created"`
	LastSeen  time.Time `json:"lastSeen"`
}

type persisted struct {
	Devices      []*Device `json:"devices"`
	AllowControl bool      `json:"allowControl"`
}

type Store struct {
	mu   sync.Mutex
	dir  string
	data persisted

	pairCode    string
	pairExpires time.Time
	pairFails   int
}

const (
	pairTTL      = 5 * time.Minute
	pairMaxFails = 5
)

func OpenStore(dir string) (*Store, error) {
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return nil, err
	}
	s := &Store{dir: dir, data: persisted{AllowControl: true}}
	b, err := os.ReadFile(filepath.Join(dir, "state.json"))
	if err == nil {
		if err := json.Unmarshal(b, &s.data); err != nil {
			return nil, fmt.Errorf("state.json 손상: %w", err)
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}
	return s, nil
}

func (s *Store) saveLocked() {
	b, _ := json.MarshalIndent(&s.data, "", "  ")
	tmp := filepath.Join(s.dir, "state.json.tmp")
	if err := os.WriteFile(tmp, b, 0o600); err == nil {
		_ = os.Rename(tmp, filepath.Join(s.dir, "state.json"))
	}
}

func randHex(n int) string {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return hex.EncodeToString(b)
}

func hashToken(tok string) string {
	h := sha256.Sum256([]byte(tok))
	return hex.EncodeToString(h[:])
}

// StartPairing opens a pairing window with a fresh one-time 8-digit code.
func (s *Store) StartPairing() (string, time.Time) {
	s.mu.Lock()
	defer s.mu.Unlock()
	n, err := rand.Int(rand.Reader, big.NewInt(100000000))
	if err != nil {
		panic(err)
	}
	s.pairCode = fmt.Sprintf("%08d", n.Int64())
	s.pairExpires = time.Now().Add(pairTTL)
	s.pairFails = 0
	return s.pairCode, s.pairExpires
}

func (s *Store) StopPairing() {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.pairCode = ""
}

func (s *Store) PairingState() (code string, expires time.Time, active bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.pairCode == "" || time.Now().After(s.pairExpires) {
		s.pairCode = ""
		return "", time.Time{}, false
	}
	return s.pairCode, s.pairExpires, true
}

var errPairClosed = errors.New("페어링이 열려 있지 않습니다. PC에서 '새 기기 연결'을 먼저 누르세요")
var errPairWrong = errors.New("연결 코드가 올바르지 않습니다")

// Pair consumes the one-time code and registers a device, returning its token.
func (s *Store) Pair(code, name string) (*Device, string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.pairCode == "" || time.Now().After(s.pairExpires) {
		s.pairCode = ""
		return nil, "", errPairClosed
	}
	if subtle.ConstantTimeCompare([]byte(code), []byte(s.pairCode)) != 1 {
		s.pairFails++
		if s.pairFails >= pairMaxFails {
			s.pairCode = "" // brute-force guard: close the window
		}
		return nil, "", errPairWrong
	}
	s.pairCode = "" // single use
	if name == "" {
		name = "내 폰"
	}
	if len([]rune(name)) > 40 {
		name = string([]rune(name)[:40])
	}
	tok := randHex(32)
	d := &Device{ID: randHex(8), Name: name, TokenHash: hashToken(tok), Created: time.Now(), LastSeen: time.Now()}
	s.data.Devices = append(s.data.Devices, d)
	s.saveLocked()
	return d, tok, nil
}

func (s *Store) Auth(tok string) *Device {
	if tok == "" {
		return nil
	}
	h := hashToken(tok)
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, d := range s.data.Devices {
		if subtle.ConstantTimeCompare([]byte(h), []byte(d.TokenHash)) == 1 {
			if time.Since(d.LastSeen) > time.Minute {
				d.LastSeen = time.Now()
				s.saveLocked()
			}
			return d
		}
	}
	return nil
}

func (s *Store) Devices() []Device {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := make([]Device, 0, len(s.data.Devices))
	for _, d := range s.data.Devices {
		out = append(out, *d)
	}
	return out
}

func (s *Store) Revoke(id string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	for i, d := range s.data.Devices {
		if d.ID == id {
			s.data.Devices = append(s.data.Devices[:i], s.data.Devices[i+1:]...)
			s.saveLocked()
			return true
		}
	}
	return false
}

// Valid reports whether a device is still paired (used to cut live sessions on revoke).
func (s *Store) Valid(id string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, d := range s.data.Devices {
		if d.ID == id {
			return true
		}
	}
	return false
}

func (s *Store) AllowControl() bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.data.AllowControl
}

func (s *Store) SetAllowControl(v bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.data.AllowControl = v
	s.saveLocked()
}

// LoadOrCreateCert returns the agent's long-lived self-signed certificate and
// its SHA-256 fingerprint. Phones pin this fingerprint at pairing time, so a
// man-in-the-middle cannot impersonate the PC even on a hostile network.
func (s *Store) LoadOrCreateCert() (tls.Certificate, string, error) {
	cp, kp := filepath.Join(s.dir, "cert.pem"), filepath.Join(s.dir, "key.pem")
	if cert, err := tls.LoadX509KeyPair(cp, kp); err == nil {
		return cert, fingerprint(cert.Certificate[0]), nil
	}
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return tls.Certificate{}, "", err
	}
	serial, _ := rand.Int(rand.Reader, new(big.Int).Lsh(big.NewInt(1), 120))
	tmpl := &x509.Certificate{
		SerialNumber:          serial,
		Subject:               pkix.Name{CommonName: "MyLink PC"},
		NotBefore:             time.Now().Add(-time.Hour),
		NotAfter:              time.Now().AddDate(20, 0, 0),
		KeyUsage:              x509.KeyUsageDigitalSignature,
		ExtKeyUsage:           []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
		BasicConstraintsValid: true,
		DNSNames:              []string{"mylink.local"},
	}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, tmpl, &key.PublicKey, key)
	if err != nil {
		return tls.Certificate{}, "", err
	}
	keyDER, err := x509.MarshalECPrivateKey(key)
	if err != nil {
		return tls.Certificate{}, "", err
	}
	if err := os.WriteFile(cp, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}), 0o600); err != nil {
		return tls.Certificate{}, "", err
	}
	if err := os.WriteFile(kp, pem.EncodeToMemory(&pem.Block{Type: "EC PRIVATE KEY", Bytes: keyDER}), 0o600); err != nil {
		return tls.Certificate{}, "", err
	}
	cert, err := tls.LoadX509KeyPair(cp, kp)
	if err != nil {
		return tls.Certificate{}, "", err
	}
	return cert, fingerprint(der), nil
}

func fingerprint(der []byte) string {
	h := sha256.Sum256(der)
	return hex.EncodeToString(h[:])
}
