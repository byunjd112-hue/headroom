package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"
)

// The Claude folder gathers the user's Telegram material on the PC as plain
// files Claude can read: media and documents Telegram saved on the phone, and
// chat history exported from Telegram Desktop converted to Markdown, plus an
// INDEX.md that lists everything. Nothing leaves the PC; Claude only sees the
// folder once the user adds it in the Claude app.

const (
	claudePhoneDir  = "텔레그램 폰 파일"
	claudeChatDir   = "텔레그램 대화"
	claudeDropDir   = "텔레그램 내보내기 넣는 곳"
	claudeIndex     = "INDEX.md"
	claudeManifest  = ".mylink-claude.json"
	claudeMaxFile   = 300 << 20 // larger videos are listed in the index but not copied
	claudeAutoEvery = 30 * time.Minute
)

// Where Telegram keeps files on Android, relative to shared storage.
// Android 11+ Telegram writes to Android/media/<package>; "save to gallery"
// and "save to downloads" land in the ordinary folders.
var telegramPhoneDirs = []string{
	"Android/media/org.telegram.messenger/Telegram",
	"Android/media/org.telegram.messenger.web/Telegram",
	"Android/media/org.telegram.plus/Telegram",
	"Android/media/org.thunderdog.challegram",
	"Telegram",
	"Download/Telegram",
	"Pictures/Telegram",
	"Movies/Telegram",
	"Music/Telegram",
	"Documents/Telegram",
}

type phoneFileRec struct {
	Size  int64 `json:"size"`
	Mtime int64 `json:"mtime"`
}

type chatRec struct {
	Name     string `json:"name"`
	Type     string `json:"type"`
	File     string `json:"file"`
	Messages int    `json:"messages"`
	First    string `json:"first"`
	Last     string `json:"last"`
}

type claudeManifestT struct {
	Auto       *bool                   `json:"auto"`
	PhoneFiles map[string]phoneFileRec `json:"phoneFiles"`
	Big        map[string]int64        `json:"big"`     // phone path -> size, too large to copy
	Exports    map[string]int64        `json:"exports"` // result.json path -> mtime already converted
	Chats      map[string]chatRec      `json:"chats"`   // chat id -> summary
	LastPhone  int64                   `json:"lastPhone"`
}

type claudeResult struct {
	At       int64    `json:"at"`
	NewFiles int      `json:"newFiles"`
	Files    int      `json:"files"`
	Chats    int      `json:"chats"`
	Messages int      `json:"messages"`
	PhoneOK  bool     `json:"phoneOK"`
	Notes    []string `json:"notes"`
}

type Collector struct {
	app     *App
	base    string
	mu      sync.Mutex
	running bool
	stage   string
	last    *claudeResult
	m       claudeManifestT
}

func claudeBaseDir() string {
	home, err := os.UserHomeDir()
	if err != nil {
		home = os.TempDir()
	}
	return filepath.Join(home, "Documents", "MyLink-Claude")
}

func NewCollector(a *App, base string) *Collector {
	c := &Collector{app: a, base: base}
	b, err := os.ReadFile(filepath.Join(base, claudeManifest))
	if err == nil {
		_ = json.Unmarshal(b, &c.m)
	}
	if c.m.PhoneFiles == nil {
		c.m.PhoneFiles = map[string]phoneFileRec{}
	}
	if c.m.Big == nil {
		c.m.Big = map[string]int64{}
	}
	if c.m.Exports == nil {
		c.m.Exports = map[string]int64{}
	}
	if c.m.Chats == nil {
		c.m.Chats = map[string]chatRec{}
	}
	return c
}

func (c *Collector) Auto() bool {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.m.Auto == nil || *c.m.Auto
}

func (c *Collector) SetAuto(on bool) {
	c.mu.Lock()
	c.m.Auto = &on
	c.mu.Unlock()
	c.save()
}

func (c *Collector) save() {
	c.mu.Lock()
	b, _ := json.MarshalIndent(&c.m, "", " ")
	c.mu.Unlock()
	if os.MkdirAll(c.base, 0o755) != nil {
		return
	}
	tmp := filepath.Join(c.base, claudeManifest+".tmp")
	if os.WriteFile(tmp, b, 0o600) == nil {
		_ = os.Rename(tmp, filepath.Join(c.base, claudeManifest))
	}
}

func (c *Collector) setStage(s string) {
	c.mu.Lock()
	c.stage = s
	c.mu.Unlock()
}

func (c *Collector) Status() map[string]any {
	c.mu.Lock()
	defer c.mu.Unlock()
	return map[string]any{
		"dir": c.base, "running": c.running, "stage": c.stage, "last": c.last,
		"auto": c.m.Auto == nil || *c.m.Auto, "phone": c.app.hub.anyConnected(),
	}
}

// Start runs one collection in the background; false if one is already running.
func (c *Collector) Start() bool {
	c.mu.Lock()
	if c.running {
		c.mu.Unlock()
		return false
	}
	c.running = true
	c.mu.Unlock()
	go func() {
		res := c.run(context.Background())
		c.mu.Lock()
		c.running, c.stage, c.last = false, "", res
		c.mu.Unlock()
	}()
	return true
}

// AutoLoop collects every half hour while auto mode is on.
func (c *Collector) AutoLoop() {
	time.Sleep(time.Minute) // let the phone reconnect after start-up first
	for {
		if c.Auto() {
			c.Start()
		}
		time.Sleep(claudeAutoEvery)
	}
}

func (c *Collector) run(ctx context.Context) *claudeResult {
	res := &claudeResult{At: time.Now().Unix()}
	for _, d := range []string{claudePhoneDir, claudeChatDir, claudeDropDir} {
		_ = os.MkdirAll(filepath.Join(c.base, d), 0o755)
	}
	if pc, err := c.app.hub.get(""); err != nil {
		res.Notes = append(res.Notes, "폰이 연결되어 있지 않아 폰 파일은 건너뛰었습니다 (폰 앱에서 'PC에서 내 폰 파일 사용'을 켜 주세요)")
	} else {
		res.PhoneOK = true
		if err := c.pullPhone(ctx, pc, res); err != nil {
			res.Notes = append(res.Notes, "폰 파일 가져오기 중단: "+err.Error())
		}
	}
	c.setStage("텔레그램 대화 기록 변환 중")
	c.convertExports(res)
	c.mu.Lock()
	res.Files = len(c.m.PhoneFiles)
	res.Chats = len(c.m.Chats)
	for _, ch := range c.m.Chats {
		res.Messages += ch.Messages
	}
	c.mu.Unlock()
	c.save()
	c.setStage("색인 만드는 중")
	if err := c.writeIndex(); err != nil {
		res.Notes = append(res.Notes, "INDEX.md 저장 실패: "+err.Error())
	}
	return res
}

// ---------- phone side ----------

func phoneList(ctx context.Context, pc *phoneConn, p string) (Listing, error) {
	var l Listing
	cctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	data, err := pc.call(cctx, "list", map[string]string{"path": p})
	if err != nil {
		return l, err
	}
	return l, json.Unmarshal(data, &l)
}

func (c *Collector) pullPhone(ctx context.Context, pc *phoneConn, res *claudeResult) error {
	c.setStage("폰에서 텔레그램 폴더 찾는 중")
	top, err := phoneList(ctx, pc, "")
	if err != nil {
		return err
	}
	root := ""
	for _, e := range top.Entries {
		if e.Name == "내장 저장공간" {
			root = e.Path
		}
	}
	type item struct {
		e   Entry
		rel string
	}
	var files []item
	var walk func(p, rel string, depth int)
	walk = func(p, rel string, depth int) {
		if depth > 8 || ctx.Err() != nil {
			return
		}
		l, err := phoneList(ctx, pc, p)
		if err != nil {
			return // folder absent on this phone
		}
		for _, e := range l.Entries {
			if strings.HasPrefix(e.Name, ".") || !validName(e.Name) {
				continue
			}
			r := path.Join(rel, e.Name)
			if e.Dir {
				walk(e.Path, r, depth+1)
			} else {
				files = append(files, item{e, r})
			}
		}
	}
	for _, d := range telegramPhoneDirs {
		p := d
		if root != "" {
			p = strings.TrimRight(root, "/") + "/" + d
		}
		walk(p, d, 0)
	}

	todo := []item{}
	c.mu.Lock()
	for _, it := range files {
		if it.e.Size > claudeMaxFile {
			c.m.Big[it.e.Path] = it.e.Size
			continue
		}
		rec, ok := c.m.PhoneFiles[it.e.Path]
		local := filepath.Join(c.base, claudePhoneDir, filepath.FromSlash(it.rel))
		if st, err := os.Stat(local); ok && err == nil && rec.Size == it.e.Size && rec.Mtime == it.e.Mtime && st.Size() == it.e.Size {
			continue
		}
		todo = append(todo, it)
	}
	c.mu.Unlock()

	var errs int
	for i, it := range todo {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		c.setStage(fmt.Sprintf("폰 파일 가져오는 중 %d/%d", i+1, len(todo)))
		local := filepath.Join(c.base, claudePhoneDir, filepath.FromSlash(it.rel))
		if err := c.pullOne(ctx, pc, it.e, local); err != nil {
			errs++
			if errs > 20 {
				return fmt.Errorf("오류가 계속되어 멈췄습니다 (%v)", err)
			}
			continue
		}
		res.NewFiles++
		c.mu.Lock()
		c.m.PhoneFiles[it.e.Path] = phoneFileRec{it.e.Size, it.e.Mtime}
		c.mu.Unlock()
		if res.NewFiles%50 == 0 {
			c.save()
		}
	}
	if errs > 0 {
		res.Notes = append(res.Notes, fmt.Sprintf("폰 파일 %d개는 가져오지 못했습니다 (다음 번에 다시 시도)", errs))
	}
	c.mu.Lock()
	c.m.LastPhone = time.Now().Unix()
	c.mu.Unlock()
	return nil
}

func (c *Collector) pullOne(ctx context.Context, pc *phoneConn, e Entry, local string) error {
	if err := os.MkdirAll(filepath.Dir(local), 0o755); err != nil {
		return err
	}
	tmp := local + ".part"
	err := c.app.phoneSend(ctx, pc, e.Path, func(req *http.Request, _ string) error {
		f, err := os.Create(tmp)
		if err != nil {
			return err
		}
		n, err := io.Copy(f, req.Body)
		if cerr := f.Close(); err == nil {
			err = cerr
		}
		if err == nil && n != e.Size {
			err = errors.New("전송이 중간에 끊겼습니다")
		}
		return err
	})
	if err != nil {
		os.Remove(tmp)
		return err
	}
	if err := os.Rename(tmp, local); err != nil {
		os.Remove(tmp)
		return err
	}
	if e.Mtime > 0 {
		t := time.Unix(e.Mtime, 0)
		_ = os.Chtimes(local, t, t)
	}
	return nil
}

// ---------- Telegram Desktop export -> Markdown ----------

type tgMsg struct {
	ID            int64           `json:"id"`
	Type          string          `json:"type"`
	Date          string          `json:"date"`
	From          string          `json:"from"`
	Actor         string          `json:"actor"`
	Action        string          `json:"action"`
	Text          json.RawMessage `json:"text"`
	Photo         string          `json:"photo"`
	File          string          `json:"file"`
	FileName      string          `json:"file_name"`
	MediaType     string          `json:"media_type"`
	StickerEmoji  string          `json:"sticker_emoji"`
	ForwardedFrom string          `json:"forwarded_from"`
	ReplyTo       int64           `json:"reply_to_message_id"`
}

type tgChat struct {
	Name     string  `json:"name"`
	Type     string  `json:"type"`
	ID       int64   `json:"id"`
	Messages []tgMsg `json:"messages"`
}

type tgExport struct {
	tgChat
	Chats *struct {
		List []tgChat `json:"list"`
	} `json:"chats"`
	LeftChats *struct {
		List []tgChat `json:"list"`
	} `json:"left_chats"`
}

// tgText flattens Telegram's text field: a string, or a list of strings and
// {type, text} entities.
func tgText(raw json.RawMessage) string {
	if len(raw) == 0 {
		return ""
	}
	var s string
	if json.Unmarshal(raw, &s) == nil {
		return s
	}
	var parts []json.RawMessage
	if json.Unmarshal(raw, &parts) != nil {
		return ""
	}
	var b strings.Builder
	for _, p := range parts {
		var ps string
		if json.Unmarshal(p, &ps) == nil {
			b.WriteString(ps)
			continue
		}
		var ent struct {
			Type, Text, Href string
		}
		if json.Unmarshal(p, &ent) == nil {
			b.WriteString(ent.Text)
			if ent.Href != "" && ent.Href != ent.Text {
				b.WriteString(" (" + ent.Href + ")")
			}
		}
	}
	return b.String()
}

func tgDate(d string) string {
	if t, err := time.Parse("2006-01-02T15:04:05", d); err == nil {
		return t.Format("2006-01-02 15:04")
	}
	return d
}

func chatTypeKo(t string) string {
	switch t {
	case "personal_chat":
		return "1:1 대화"
	case "private_group", "private_supergroup", "public_supergroup":
		return "그룹"
	case "private_channel", "public_channel":
		return "채널"
	case "bot_chat":
		return "봇"
	case "saved_messages":
		return "저장한 메시지"
	}
	return t
}

func safeFileName(s string) string {
	s = strings.Map(func(r rune) rune {
		if strings.ContainsRune(`<>:"/\|?*`, r) || r < 32 {
			return '_'
		}
		return r
	}, strings.TrimSpace(s))
	s = strings.TrimRight(s, ". ")
	if r := []rune(s); len(r) > 60 {
		s = string(r[:60])
	}
	if s == "" {
		s = "이름 없음"
	}
	return s
}

func chatMarkdown(ch tgChat, src string) (string, chatRec) {
	name := ch.Name
	if name == "" {
		name = chatTypeKo(ch.Type)
	}
	rec := chatRec{Name: name, Type: chatTypeKo(ch.Type)}
	var b strings.Builder
	n := 0
	for _, m := range ch.Messages {
		date := tgDate(m.Date)
		if rec.First == "" {
			rec.First = date
		}
		rec.Last = date
		if m.Type == "service" {
			if m.Action != "" {
				fmt.Fprintf(&b, "- [%s] _(%s %s)_\n", date, m.Actor, m.Action)
			}
			continue
		}
		n++
		who := m.From
		if who == "" {
			who = "?"
		}
		text := strings.ReplaceAll(tgText(m.Text), "\n", "\n  ")
		var extra []string
		if m.ForwardedFrom != "" {
			extra = append(extra, "전달: "+m.ForwardedFrom)
		}
		if m.ReplyTo != 0 {
			extra = append(extra, fmt.Sprintf("답장 #%d", m.ReplyTo))
		}
		switch {
		case m.Photo != "":
			extra = append(extra, "사진 "+m.Photo)
		case m.StickerEmoji != "":
			extra = append(extra, "스티커 "+m.StickerEmoji)
		case m.FileName != "" || m.File != "":
			f := m.FileName
			if f == "" {
				f = m.File
			}
			kind := "파일"
			switch m.MediaType {
			case "video_file", "video_message", "animation":
				kind = "동영상"
			case "voice_message", "audio_file":
				kind = "음성/오디오"
			}
			extra = append(extra, kind+" "+f)
		}
		line := fmt.Sprintf("- [%s] **%s** (#%d): %s", date, who, m.ID, text)
		if len(extra) > 0 {
			line += " _[" + strings.Join(extra, " · ") + "]_"
		}
		b.WriteString(line + "\n")
	}
	rec.Messages = n
	head := fmt.Sprintf("# 텔레그램 대화: %s\n\n- 종류: %s\n- 메시지: %d개\n- 기간: %s ~ %s\n- 원본: %s\n\n", name, rec.Type, n, rec.First, rec.Last, src)
	return head + b.String(), rec
}

// exportFiles finds result.json files from Telegram Desktop's "Export chat
// history" / "Export Telegram data", newest last.
func (c *Collector) exportFiles() []string {
	var roots []string
	if home, err := os.UserHomeDir(); err == nil {
		roots = append(roots, filepath.Join(home, "Downloads", "Telegram Desktop"))
	}
	roots = append(roots, filepath.Join(c.base, claudeDropDir))
	type fe struct {
		p string
		t time.Time
	}
	var found []fe
	for _, r := range roots {
		base := strings.Count(r, string(filepath.Separator))
		_ = filepath.WalkDir(r, func(p string, d fs.DirEntry, err error) error {
			if err != nil {
				return nil
			}
			if d.IsDir() && strings.Count(p, string(filepath.Separator))-base > 3 {
				return filepath.SkipDir
			}
			if !d.IsDir() && strings.EqualFold(d.Name(), "result.json") {
				if st, err := d.Info(); err == nil {
					found = append(found, fe{p, st.ModTime()})
				}
			}
			return nil
		})
	}
	sort.Slice(found, func(i, j int) bool { return found[i].t.Before(found[j].t) })
	out := make([]string, len(found))
	for i, f := range found {
		out[i] = f.p
	}
	return out
}

func (c *Collector) convertExports(res *claudeResult) {
	for _, p := range c.exportFiles() {
		st, err := os.Stat(p)
		if err != nil {
			continue
		}
		c.mu.Lock()
		done := c.m.Exports[p] == st.ModTime().Unix()
		c.mu.Unlock()
		if done {
			continue
		}
		b, err := os.ReadFile(p)
		if err != nil {
			continue
		}
		var ex tgExport
		if err := json.Unmarshal(b, &ex); err != nil {
			res.Notes = append(res.Notes, "텔레그램 내보내기 파일을 읽지 못했습니다 (JSON 형식으로 내보냈는지 확인): "+p)
			continue
		}
		var chats []tgChat
		if ex.Chats != nil {
			chats = append(chats, ex.Chats.List...)
		}
		if ex.LeftChats != nil {
			chats = append(chats, ex.LeftChats.List...)
		}
		if len(ex.Messages) > 0 {
			chats = append(chats, ex.tgChat)
		}
		if len(chats) == 0 {
			res.Notes = append(res.Notes, "대화가 들어 있지 않은 내보내기 파일: "+p)
		}
		for _, ch := range chats {
			if len(ch.Messages) == 0 {
				continue
			}
			md, rec := chatMarkdown(ch, filepath.Dir(p))
			key := fmt.Sprint(ch.ID)
			rec.File = safeFileName(rec.Name) + fmt.Sprintf(" (%d).md", ch.ID)
			c.mu.Lock()
			old, had := c.m.Chats[key]
			c.mu.Unlock()
			// A partial export of one chat must not replace a fuller one.
			if had && old.Messages > rec.Messages && old.Last >= rec.Last {
				continue
			}
			if had && old.File != rec.File {
				os.Remove(filepath.Join(c.base, claudeChatDir, old.File))
			}
			if err := os.WriteFile(filepath.Join(c.base, claudeChatDir, rec.File), []byte(md), 0o644); err != nil {
				res.Notes = append(res.Notes, "대화 저장 실패: "+err.Error())
				continue
			}
			c.mu.Lock()
			c.m.Chats[key] = rec
			c.mu.Unlock()
		}
		c.mu.Lock()
		c.m.Exports[p] = st.ModTime().Unix()
		c.mu.Unlock()
	}
}

// ---------- INDEX.md ----------

func humanSize(n int64) string {
	switch {
	case n >= 1<<30:
		return fmt.Sprintf("%.1fGB", float64(n)/(1<<30))
	case n >= 1<<20:
		return fmt.Sprintf("%.1fMB", float64(n)/(1<<20))
	case n >= 1<<10:
		return fmt.Sprintf("%dKB", n>>10)
	}
	return fmt.Sprintf("%dB", n)
}

var mediaExt = map[string]bool{
	".jpg": true, ".jpeg": true, ".png": true, ".webp": true, ".gif": true, ".heic": true,
	".mp4": true, ".mov": true, ".webm": true, ".mkv": true, ".ogg": true, ".oga": true,
	".opus": true, ".mp3": true, ".m4a": true, ".tgs": true,
}

func (c *Collector) writeIndex() error {
	var b strings.Builder
	b.WriteString("# MyLink · Claude용 자료 색인\n\n")
	fmt.Fprintf(&b, "갱신: %s · MyLink가 자동으로 만든 파일입니다 (직접 고쳐도 다음 갱신 때 덮어씁니다).\n\n", time.Now().Format("2006-01-02 15:04"))
	b.WriteString("이 폴더에는 이 PC 사용자의 텔레그램 자료가 들어 있습니다.\n\n")
	fmt.Fprintf(&b, "- `%s/` — 텔레그램 대화 기록 (대화방 하나당 Markdown 파일 하나, 한 줄 = 메시지 하나: `[날짜 시각] **보낸 사람** (#번호): 내용`)\n", claudeChatDir)
	fmt.Fprintf(&b, "- `%s/` — 폰의 텔레그램이 저장한 사진·동영상·문서 (폰의 폴더 구조 그대로)\n", claudePhoneDir)
	fmt.Fprintf(&b, "- `%s/` — 텔레그램 데스크톱에서 내보낸 폴더를 여기에 넣으면 대화가 변환됩니다\n\n", claudeDropDir)

	c.mu.Lock()
	chats := make([]chatRec, 0, len(c.m.Chats))
	for _, ch := range c.m.Chats {
		chats = append(chats, ch)
	}
	big := make([]string, 0, len(c.m.Big))
	for p, n := range c.m.Big {
		big = append(big, fmt.Sprintf("- %s (%s)", p, humanSize(n)))
	}
	lastPhone := c.m.LastPhone
	c.mu.Unlock()

	sort.Slice(chats, func(i, j int) bool { return chats[i].Last > chats[j].Last })
	fmt.Fprintf(&b, "## 대화 (%d개, 최근 순)\n\n", len(chats))
	if len(chats) == 0 {
		b.WriteString("아직 없습니다. PC의 텔레그램 데스크톱 → 설정 → 고급 → 텔레그램 데이터 내보내기(형식: JSON)를 하면 다음 갱신 때 여기에 나타납니다.\n\n")
	} else {
		b.WriteString("| 대화 | 종류 | 메시지 | 기간 | 파일 |\n|---|---|---:|---|---|\n")
		for _, ch := range chats {
			fmt.Fprintf(&b, "| %s | %s | %d | %s ~ %s | [%s](<%s/%s>) |\n",
				strings.ReplaceAll(ch.Name, "|", "/"), ch.Type, ch.Messages, ch.First, ch.Last,
				strings.ReplaceAll(ch.File, "|", "/"), claudeChatDir, ch.File)
		}
		b.WriteString("\n")
	}

	// Phone files: totals per folder, and every non-media file by name so documents are findable.
	type agg struct {
		n    int
		size int64
	}
	per := map[string]*agg{}
	var docs []string
	root := filepath.Join(c.base, claudePhoneDir)
	_ = filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() || strings.HasSuffix(p, ".part") {
			return nil
		}
		rel, _ := filepath.Rel(root, p)
		rel = filepath.ToSlash(rel)
		dir := path.Dir(rel)
		st, _ := d.Info()
		a := per[dir]
		if a == nil {
			a = &agg{}
			per[dir] = a
		}
		a.n++
		if st != nil {
			a.size += st.Size()
		}
		if !mediaExt[strings.ToLower(filepath.Ext(p))] {
			docs = append(docs, rel)
		}
		return nil
	})
	dirs := make([]string, 0, len(per))
	for d := range per {
		dirs = append(dirs, d)
	}
	sort.Strings(dirs)
	b.WriteString("## 폰 텔레그램 파일\n\n")
	if lastPhone > 0 {
		fmt.Fprintf(&b, "마지막으로 폰에서 가져온 시각: %s\n\n", time.Unix(lastPhone, 0).Format("2006-01-02 15:04"))
	}
	if len(dirs) == 0 {
		b.WriteString("아직 없습니다.\n\n")
	} else {
		b.WriteString("| 폴더 | 파일 수 | 크기 |\n|---|---:|---:|\n")
		for _, d := range dirs {
			fmt.Fprintf(&b, "| %s | %d | %s |\n", d, per[d].n, humanSize(per[d].size))
		}
		b.WriteString("\n")
	}
	if len(docs) > 0 {
		sort.Strings(docs)
		fmt.Fprintf(&b, "### 문서·기타 파일 (%d개)\n\n", len(docs))
		for i, d := range docs {
			if i == 2000 {
				fmt.Fprintf(&b, "- … 외 %d개\n", len(docs)-i)
				break
			}
			fmt.Fprintf(&b, "- [%s](<%s/%s>)\n", d, claudePhoneDir, d)
		}
		b.WriteString("\n")
	}
	if len(big) > 0 {
		sort.Strings(big)
		b.WriteString("### 너무 커서 복사하지 않은 파일 (폰에만 있음)\n\n" + strings.Join(big, "\n") + "\n")
	}
	return os.WriteFile(filepath.Join(c.base, claudeIndex), []byte(b.String()), 0o644)
}

func (h *Hub) anyConnected() bool {
	h.mu.Lock()
	defer h.mu.Unlock()
	return len(h.phones) > 0
}
