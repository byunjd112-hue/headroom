package main

import (
	"archive/zip"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

type Entry struct {
	Name  string `json:"name"`
	Path  string `json:"path"`
	Dir   bool   `json:"dir"`
	Size  int64  `json:"size"`
	Mtime int64  `json:"mtime"`
}

// Listing is the shape both the PC file API and the phone file tunnel return,
// so one browser UI can drive either side. The server always supplies full
// paths; the client never does path arithmetic.
type Listing struct {
	Path    string  `json:"path"`
	Parent  string  `json:"parent"`
	Title   string  `json:"title"`
	IsRoot  bool    `json:"isRoot"`
	Entries []Entry `json:"entries"`
}

func writeJSON(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	_ = json.NewEncoder(w).Encode(v)
}

func httpErr(w http.ResponseWriter, code int, msg string) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(map[string]string{"error": msg})
}

func readJSON(r *http.Request, v any) error {
	return json.NewDecoder(io.LimitReader(r.Body, 4<<20)).Decode(v)
}

func cleanAbs(p string) (string, error) {
	if p == "" {
		return "", errors.New("경로가 비어 있습니다")
	}
	p = filepath.Clean(p)
	if !filepath.IsAbs(p) {
		return "", errors.New("절대 경로가 아닙니다")
	}
	return p, nil
}

func validName(n string) bool {
	return n != "" && n != "." && n != ".." && !strings.ContainsAny(n, `/\`) && !strings.ContainsRune(n, 0)
}

func attachmentHeader(w http.ResponseWriter, name string) {
	w.Header().Set("Content-Disposition", "attachment; filename*=UTF-8''"+url.PathEscape(name))
}

// uniquePath avoids silently overwriting: "a.txt" -> "a (1).txt".
func uniquePath(dir, name string) string {
	p := filepath.Join(dir, name)
	if _, err := os.Lstat(p); err != nil {
		return p
	}
	ext := filepath.Ext(name)
	base := strings.TrimSuffix(name, ext)
	for i := 1; ; i++ {
		p = filepath.Join(dir, fmt.Sprintf("%s (%d)%s", base, i, ext))
		if _, err := os.Lstat(p); err != nil {
			return p
		}
	}
}

func listRoots() Listing {
	l := Listing{Title: "내 PC", IsRoot: true}
	seen := map[string]bool{}
	add := func(name, p string) {
		if p == "" || seen[p] {
			return
		}
		if st, err := os.Stat(p); err == nil && st.IsDir() {
			seen[p] = true
			l.Entries = append(l.Entries, Entry{Name: name, Path: p, Dir: true, Mtime: st.ModTime().Unix()})
		}
	}
	if home, err := os.UserHomeDir(); err == nil {
		add("바탕 화면", filepath.Join(home, "Desktop"))
		add("다운로드", filepath.Join(home, "Downloads"))
		add("문서", filepath.Join(home, "Documents"))
		add("사진", filepath.Join(home, "Pictures"))
		add("홈 폴더", home)
	}
	for _, d := range driveRoots() {
		add(d, d)
	}
	return l
}

func listDir(p string) (Listing, error) {
	des, err := os.ReadDir(p)
	if err != nil {
		return Listing{}, err
	}
	parent := filepath.Dir(p)
	if parent == p {
		parent = ""
	}
	l := Listing{Path: p, Parent: parent, Title: p, Entries: make([]Entry, 0, len(des))}
	for _, de := range des {
		e := Entry{Name: de.Name(), Path: filepath.Join(p, de.Name())}
		// Stat (not Lstat) so shortcuts/symlinked folders open as folders.
		if st, err := os.Stat(e.Path); err == nil {
			e.Dir, e.Size, e.Mtime = st.IsDir(), st.Size(), st.ModTime().Unix()
			if e.Dir {
				e.Size = 0
			}
		} else {
			e.Dir = de.IsDir()
		}
		l.Entries = append(l.Entries, e)
	}
	sort.Slice(l.Entries, func(i, j int) bool {
		a, b := l.Entries[i], l.Entries[j]
		if a.Dir != b.Dir {
			return a.Dir
		}
		return strings.ToLower(a.Name) < strings.ToLower(b.Name)
	})
	return l, nil
}

func copyFile(src, dst string) error {
	in, err := os.Open(src)
	if err != nil {
		return err
	}
	defer in.Close()
	st, err := in.Stat()
	if err != nil {
		return err
	}
	out, err := os.OpenFile(dst, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o644)
	if err != nil {
		return err
	}
	if _, err := io.Copy(out, in); err != nil {
		out.Close()
		os.Remove(dst)
		return err
	}
	if err := out.Close(); err != nil {
		return err
	}
	return os.Chtimes(dst, st.ModTime(), st.ModTime())
}

func copyTree(src, dst string) error {
	st, err := os.Stat(src)
	if err != nil {
		return err
	}
	if !st.IsDir() {
		return copyFile(src, dst)
	}
	if err := os.Mkdir(dst, 0o755); err != nil {
		return err
	}
	des, err := os.ReadDir(src)
	if err != nil {
		return err
	}
	for _, de := range des {
		if err := copyTree(filepath.Join(src, de.Name()), filepath.Join(dst, de.Name())); err != nil {
			return err
		}
	}
	return nil
}

func isInside(child, parent string) bool {
	rel, err := filepath.Rel(parent, child)
	return err == nil && rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator))
}

func moveOrCopy(paths []string, dest string, move bool) error {
	dest, err := cleanAbs(dest)
	if err != nil {
		return err
	}
	for _, p := range paths {
		src, err := cleanAbs(p)
		if err != nil {
			return err
		}
		if isInside(dest, src) {
			return fmt.Errorf("'%s'을(를) 자기 자신 안으로 옮길 수 없습니다", filepath.Base(src))
		}
		if move && filepath.Dir(src) == dest {
			continue
		}
		target := uniquePath(dest, filepath.Base(src))
		if move {
			if err := os.Rename(src, target); err == nil {
				continue
			}
			// Different drive: fall back to copy, then remove the source.
			if err := copyTree(src, target); err != nil {
				return err
			}
			if err := os.RemoveAll(src); err != nil {
				return err
			}
		} else if err := copyTree(src, target); err != nil {
			return err
		}
	}
	return nil
}

func zipDir(w io.Writer, root string) error {
	zw := zip.NewWriter(w)
	base := filepath.Dir(root)
	err := filepath.WalkDir(root, func(p string, d os.DirEntry, err error) error {
		if err != nil || d.IsDir() || !d.Type().IsRegular() {
			return nil // skip unreadable entries instead of aborting the archive
		}
		rel, _ := filepath.Rel(base, p)
		info, err := d.Info()
		if err != nil {
			return nil
		}
		hdr, _ := zip.FileInfoHeader(info)
		hdr.Name = filepath.ToSlash(rel)
		hdr.Method = zip.Store
		f, err := os.Open(p)
		if err != nil {
			return nil
		}
		defer f.Close()
		fw, err := zw.CreateHeader(hdr)
		if err != nil {
			return err
		}
		_, err = io.Copy(fw, f)
		return err
	})
	if err != nil {
		return err
	}
	return zw.Close()
}

// registerLocalFS mounts the PC's own file system under prefix (e.g. /api/fs).
func registerLocalFS(mux *http.ServeMux, prefix string, wrap func(http.HandlerFunc) http.Handler) {
	mux.Handle("GET "+prefix+"/list", wrap(func(w http.ResponseWriter, r *http.Request) {
		p := r.URL.Query().Get("path")
		if p == "" {
			writeJSON(w, listRoots())
			return
		}
		p, err := cleanAbs(p)
		if err != nil {
			httpErr(w, 400, err.Error())
			return
		}
		l, err := listDir(p)
		if err != nil {
			httpErr(w, 400, "폴더를 열 수 없습니다: "+err.Error())
			return
		}
		writeJSON(w, l)
	}))

	mux.Handle("GET "+prefix+"/download", wrap(func(w http.ResponseWriter, r *http.Request) {
		p, err := cleanAbs(r.URL.Query().Get("path"))
		if err != nil {
			httpErr(w, 400, err.Error())
			return
		}
		st, err := os.Stat(p)
		if err != nil {
			httpErr(w, 404, "파일을 찾을 수 없습니다")
			return
		}
		if st.IsDir() {
			attachmentHeader(w, filepath.Base(p)+".zip")
			w.Header().Set("Content-Type", "application/zip")
			_ = zipDir(w, p)
			return
		}
		f, err := os.Open(p)
		if err != nil {
			httpErr(w, 403, "파일을 열 수 없습니다: "+err.Error())
			return
		}
		defer f.Close()
		if r.URL.Query().Get("inline") == "" {
			attachmentHeader(w, filepath.Base(p))
		}
		http.ServeContent(w, r, filepath.Base(p), st.ModTime(), f)
	}))

	mux.Handle("POST "+prefix+"/upload", wrap(func(w http.ResponseWriter, r *http.Request) {
		name := r.URL.Query().Get("name")
		var dir string
		var err error
		if r.URL.Query().Get("inbox") == "1" {
			// "Share to PC" from the phone: no PC path needed.
			dir, err = inboxDir()
		} else {
			dir, err = cleanAbs(r.URL.Query().Get("dir"))
		}
		if err != nil || !validName(name) {
			httpErr(w, 400, "잘못된 업로드 경로입니다")
			return
		}
		target := uniquePath(dir, name)
		part := target + ".mylink-part"
		f, err := os.OpenFile(part, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o644)
		if err != nil {
			httpErr(w, 403, "여기에 저장할 수 없습니다: "+err.Error())
			return
		}
		_, err = io.Copy(f, r.Body)
		if cerr := f.Close(); err == nil {
			err = cerr
		}
		if err == nil {
			err = os.Rename(part, target)
		}
		if err != nil {
			os.Remove(part)
			httpErr(w, 500, "업로드 실패: "+err.Error())
			return
		}
		writeJSON(w, map[string]string{"path": target, "name": filepath.Base(target)})
	}))

	mux.Handle("POST "+prefix+"/mkdir", wrap(func(w http.ResponseWriter, r *http.Request) {
		var in struct{ Dir, Name string }
		if readJSON(r, &in) != nil || !validName(in.Name) {
			httpErr(w, 400, "폴더 이름이 올바르지 않습니다")
			return
		}
		dir, err := cleanAbs(in.Dir)
		if err != nil {
			httpErr(w, 400, err.Error())
			return
		}
		if err := os.Mkdir(filepath.Join(dir, in.Name), 0o755); err != nil {
			httpErr(w, 400, "폴더를 만들 수 없습니다: "+err.Error())
			return
		}
		writeJSON(w, map[string]bool{"ok": true})
	}))

	mux.Handle("POST "+prefix+"/rename", wrap(func(w http.ResponseWriter, r *http.Request) {
		var in struct{ Path, Name string }
		if readJSON(r, &in) != nil || !validName(in.Name) {
			httpErr(w, 400, "이름이 올바르지 않습니다")
			return
		}
		p, err := cleanAbs(in.Path)
		if err != nil {
			httpErr(w, 400, err.Error())
			return
		}
		target := filepath.Join(filepath.Dir(p), in.Name)
		if _, err := os.Lstat(target); err == nil && !strings.EqualFold(target, p) {
			httpErr(w, 409, "같은 이름이 이미 있습니다")
			return
		}
		if err := os.Rename(p, target); err != nil {
			httpErr(w, 400, "이름을 바꿀 수 없습니다: "+err.Error())
			return
		}
		writeJSON(w, map[string]bool{"ok": true})
	}))

	mvcp := func(move bool) http.HandlerFunc {
		return func(w http.ResponseWriter, r *http.Request) {
			var in struct {
				Paths []string
				Dest  string
			}
			if readJSON(r, &in) != nil || len(in.Paths) == 0 {
				httpErr(w, 400, "잘못된 요청입니다")
				return
			}
			if err := moveOrCopy(in.Paths, in.Dest, move); err != nil {
				httpErr(w, 400, err.Error())
				return
			}
			writeJSON(w, map[string]bool{"ok": true})
		}
	}
	mux.Handle("POST "+prefix+"/move", wrap(mvcp(true)))
	mux.Handle("POST "+prefix+"/copy", wrap(mvcp(false)))

	mux.Handle("POST "+prefix+"/delete", wrap(func(w http.ResponseWriter, r *http.Request) {
		var in struct{ Paths []string }
		if readJSON(r, &in) != nil || len(in.Paths) == 0 {
			httpErr(w, 400, "잘못된 요청입니다")
			return
		}
		for _, p := range in.Paths {
			p, err := cleanAbs(p)
			if err != nil || filepath.Dir(p) == p {
				httpErr(w, 400, "삭제할 수 없는 경로입니다")
				return
			}
			if err := trash(p); err != nil {
				httpErr(w, 400, "삭제 실패: "+err.Error())
				return
			}
		}
		writeJSON(w, map[string]bool{"ok": true})
	}))
}

func inboxDir() (string, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}
	d := filepath.Join(home, "Downloads", "MyLink")
	return d, os.MkdirAll(d, 0o755)
}
