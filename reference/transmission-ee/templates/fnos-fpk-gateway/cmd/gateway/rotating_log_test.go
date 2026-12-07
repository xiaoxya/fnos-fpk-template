package main

import (
	"bytes"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
)

func TestRotatingLogSizeLimit(t *testing.T) {

	path := filepath.Join(
		t.TempDir(),
		"gateway.log",
	)

	writer, err := newRotatingLog(
		path,
		64,
		3,
	)

	if err != nil {
		t.Fatal(err)
	}

	defer writer.Close()

	for i := 0; i < 100; i++ {

		record := fmt.Sprintf(
			"record-%03d-xxxxxxxxxxxxxxxx\n",
			i,
		)

		if _, err := writer.Write(
			[]byte(record),
		); err != nil {

			t.Fatal(err)
		}
	}

	files, err := filepath.Glob(path + "*")

	if err != nil {
		t.Fatal(err)
	}

	if len(files) != 4 {

		t.Fatalf(
			"expected 4 files, got %d",
			len(files),
		)
	}

	for _, file := range files {

		info, err := os.Stat(file)

		if err != nil {
			t.Fatal(err)
		}

		if info.Size() > 64 {
			t.Fatal("log file exceeds size limit")
		}

		if info.Mode().Perm() != 0600 {
			t.Fatal("unsafe log file permissions")
		}
	}

	content, err := os.ReadFile(path)

	if err != nil {
		t.Fatal(err)
	}

	if !strings.Contains(
		string(content),
		"record-099",
	) {

		t.Fatal("newest record missing")
	}
}

func TestRotatingLogExistingFile(t *testing.T) {

	path := filepath.Join(
		t.TempDir(),
		"gateway.log",
	)

	old := bytes.Repeat(
		[]byte("A"),
		60,
	)

	if err := os.WriteFile(
		path,
		old,
		0600,
	); err != nil {

		t.Fatal(err)
	}

	writer, err := newRotatingLog(
		path,
		64,
		3,
	)

	if err != nil {
		t.Fatal(err)
	}

	defer writer.Close()

	if _, err := writer.Write(
		[]byte("new record\n"),
	); err != nil {

		t.Fatal(err)
	}

	previous, err := os.ReadFile(path + ".1")

	if err != nil {
		t.Fatal(err)
	}

	if !bytes.Equal(previous, old) {
		t.Fatal("old log was not preserved")
	}
}

func TestRotatingLogConcurrentWrite(t *testing.T) {

	path := filepath.Join(
		t.TempDir(),
		"gateway.log",
	)

	writer, err := newRotatingLog(
		path,
		4096,
		3,
	)

	if err != nil {
		t.Fatal(err)
	}

	defer writer.Close()

	var wg sync.WaitGroup

	for worker := 0; worker < 16; worker++ {

		wg.Add(1)

		go func(id int) {

			defer wg.Done()

			for i := 0; i < 100; i++ {

				record := fmt.Sprintf(
					"worker=%d record=%d\n",
					id,
					i,
				)

				if _, err := writer.Write(
					[]byte(record),
				); err != nil {

					t.Error(err)

					return
				}
			}

		}(worker)
	}

	wg.Wait()

	files, err := filepath.Glob(path + "*")

	if err != nil {
		t.Fatal(err)
	}

	if len(files) > 4 {
		t.Fatal("too many rotated logs")
	}

	for _, file := range files {

		info, err := os.Stat(file)

		if err != nil {
			t.Fatal(err)
		}

		if info.Size() > 4096 {
			t.Fatal("concurrent writes exceeded file limit")
		}
	}
}

func TestRotatingLogOversizedRecord(t *testing.T) {

	path := filepath.Join(
		t.TempDir(),
		"gateway.log",
	)

	writer, err := newRotatingLog(
		path,
		64,
		3,
	)

	if err != nil {
		t.Fatal(err)
	}

	defer writer.Close()

	if _, err := writer.Write(
		bytes.Repeat([]byte("A"), 65),
	); err == nil {

		t.Fatal("oversized log record accepted")
	}
}

func TestRotatingLogClose(t *testing.T) {

	path := filepath.Join(
		t.TempDir(),
		"gateway.log",
	)

	writer, err := newRotatingLog(
		path,
		64,
		3,
	)

	if err != nil {
		t.Fatal(err)
	}

	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}

	if _, err := writer.Write(
		[]byte("closed\n"),
	); err == nil {

		t.Fatal("closed logger accepted writes")
	}

	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}
}

func TestRotatingLogRejectSymlink(t *testing.T) {

	dir := t.TempDir()

	original := filepath.Join(
		dir,
		"original",
	)

	path := filepath.Join(
		dir,
		"gateway.log",
	)

	if err := os.WriteFile(
		original,
		[]byte("original"),
		0600,
	); err != nil {

		t.Fatal(err)
	}

	if err := os.Symlink(
		original,
		path,
	); err != nil {

		t.Fatal(err)
	}

	writer, err := newRotatingLog(
		path,
		64,
		3,
	)

	if err == nil {

		writer.Close()

		t.Fatal("symlink log path accepted")
	}
}

func TestRotatingLogInvalidConfig(t *testing.T) {

	path := filepath.Join(
		t.TempDir(),
		"gateway.log",
	)

	cases := []struct {
		path    string
		size    int64
		backups int
	}{
		{"", 64, 3},
		{"relative.log", 64, 3},
		{path, 0, 3},
		{path, 64, 0},
		{path, 64, 11},
	}

	for _, tc := range cases {

		writer, err := newRotatingLog(
			tc.path,
			tc.size,
			tc.backups,
		)

		if err == nil {

			writer.Close()

			t.Fatal("invalid log configuration accepted")
		}
	}
}
