package main

import (
	"context"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const sampleExport = `{
 "chats": {"list": [
  {"name": "엄마", "type": "personal_chat", "id": 42, "messages": [
   {"id": 1, "type": "message", "date": "2026-11-30T08:15:00", "from": "엄마", "text": "밥 먹었니?"},
   {"id": 2, "type": "message", "date": "2026-11-30T08:16:10", "from": "나", "text": ["링크 ", {"type": "link", "text": "https://example.com"}], "reply_to_message_id": 1},
   {"id": 3, "type": "message", "date": "2026-11-30T09:00:00", "from": "엄마", "photo": "photos/photo_1.jpg", "text": ""}
  ]}
 ]}
}`

func TestClaudeCollector(t *testing.T) {
	store, _ := OpenStore(t.TempDir())
	app := &App{store: store, hub: NewHub(), fp: "ab", adminKey: "k", pcName: "pc"}
	dev := httptest.NewTLSServer(app.deviceMux())
	defer dev.Close()
	code, _ := store.StartPairing()
	d, tok, err := store.Pair(code, "phone")
	if err != nil {
		t.Fatal(err)
	}

	phoneRoot := t.TempDir()
	tg := filepath.Join(phoneRoot, "Android/media/org.telegram.messenger/Telegram/Telegram Documents")
	_ = os.MkdirAll(tg, 0o755)
	_ = os.WriteFile(filepath.Join(tg, "계약서.pdf"), []byte("%PDF-1.4 test"), 0o644)
	_ = os.WriteFile(filepath.Join(tg, ".nomedia"), nil, 0o644)
	_ = os.MkdirAll(filepath.Join(phoneRoot, "Download/Telegram"), 0o755)
	_ = os.WriteFile(filepath.Join(phoneRoot, "Download/Telegram/사진.jpg"), []byte("JPEG"), 0o644)
	_ = os.WriteFile(filepath.Join(phoneRoot, "unrelated.txt"), []byte("x"), 0o644)
	fakePhone(t, dev.URL, tok, phoneRoot)
	for i := 0; i < 200 && !app.hub.Connected(d.ID); i++ {
		time.Sleep(10 * time.Millisecond)
	}

	base := t.TempDir()
	c := NewCollector(app, base)
	drop := filepath.Join(base, claudeDropDir, "DataExport_2026-12-01")
	_ = os.MkdirAll(drop, 0o755)
	_ = os.WriteFile(filepath.Join(drop, "result.json"), []byte(sampleExport), 0o644)

	res := c.run(context.Background())
	if !res.PhoneOK || res.NewFiles != 2 || res.Chats != 1 || res.Messages != 3 {
		t.Fatalf("first run: %+v", res)
	}
	got, err := os.ReadFile(filepath.Join(base, claudePhoneDir, "Android/media/org.telegram.messenger/Telegram/Telegram Documents/계약서.pdf"))
	if err != nil || string(got) != "%PDF-1.4 test" {
		t.Fatalf("pdf copy: %q %v", got, err)
	}
	if _, err := os.Stat(filepath.Join(base, claudePhoneDir, "unrelated.txt")); err == nil {
		t.Fatal("non-Telegram file must not be copied")
	}
	md, err := os.ReadFile(filepath.Join(base, claudeChatDir, "엄마 (42).md"))
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{"**엄마** (#1): 밥 먹었니?", "링크 https://example.com", "답장 #1", "사진 photos/photo_1.jpg", "2026-11-30 08:15"} {
		if !strings.Contains(string(md), want) {
			t.Errorf("chat markdown missing %q:\n%s", want, md)
		}
	}
	idx, _ := os.ReadFile(filepath.Join(base, claudeIndex))
	for _, want := range []string{"| 엄마 | 1:1 대화 | 3 |", "계약서.pdf", "Download/Telegram"} {
		if !strings.Contains(string(idx), want) {
			t.Errorf("index missing %q:\n%s", want, idx)
		}
	}

	// Second run copies nothing new and keeps the chat.
	res = NewCollector(app, base).run(context.Background())
	if res.NewFiles != 0 || res.Chats != 1 {
		t.Fatalf("second run should be incremental: %+v", res)
	}
}
