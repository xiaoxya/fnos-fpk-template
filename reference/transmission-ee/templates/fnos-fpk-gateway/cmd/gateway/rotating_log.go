package main

import (
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sync"
)

const (
	defaultLogMaxMiB  = 5
	defaultLogBackups = 3
)

type RotatingLog struct {
	mu sync.Mutex

	path     string
	maxBytes int64
	backups  int

	file   *os.File
	size   int64
	closed bool
}

func newRotatingLog(
	path string,
	maxBytes int64,
	backups int,
) (*RotatingLog, error) {

	if path == "" ||
		!filepath.IsAbs(path) {
		return nil, fmt.Errorf(
			"log file must use an absolute path",
		)
	}

	if maxBytes <= 0 {
		return nil, fmt.Errorf(
			"invalid log size limit",
		)
	}

	if backups < 1 || backups > 10 {
		return nil, fmt.Errorf(
			"invalid log backup count",
		)
	}

	logger := &RotatingLog{
		path:     filepath.Clean(path),
		maxBytes: maxBytes,
		backups:  backups,
	}

	if err := logger.openLocked(); err != nil {
		return nil, err
	}

	return logger, nil
}

func (l *RotatingLog) openLocked() error {

	if info, err := os.Lstat(l.path); err == nil {

		if !info.Mode().IsRegular() {
			return fmt.Errorf(
				"log path is not a regular file",
			)
		}

	} else if !os.IsNotExist(err) {

		return err
	}

	f, err := os.OpenFile(
		l.path,
		os.O_CREATE|os.O_WRONLY|os.O_APPEND,
		0600,
	)

	if err != nil {
		return err
	}

	info, err := f.Stat()

	if err != nil {

		f.Close()

		return err
	}

	if !info.Mode().IsRegular() {

		f.Close()

		return fmt.Errorf(
			"invalid log file type",
		)
	}

	if err := f.Chmod(0600); err != nil {

		f.Close()

		return err
	}

	l.file = f
	l.size = info.Size()

	return nil
}

func (l *RotatingLog) backupPath(index int) string {

	return fmt.Sprintf(
		"%s.%d",
		l.path,
		index,
	)
}

func (l *RotatingLog) rotateLocked() error {

	if l.file != nil {

		err := l.file.Close()

		l.file = nil

		if err != nil {
			return err
		}
	}

	// Always reopen the current file, including when
	// a partial rotation operation encounters an error.

	rotateErr := func() error {

		oldest := l.backupPath(l.backups)

		if err := os.Remove(oldest); err != nil &&
			!os.IsNotExist(err) {

			return err
		}

		for i := l.backups - 1; i >= 1; i-- {

			source := l.backupPath(i)
			target := l.backupPath(i + 1)

			if err := os.Rename(
				source,
				target,
			); err != nil &&
				!os.IsNotExist(err) {

				return err
			}
		}

		if err := os.Rename(
			l.path,
			l.backupPath(1),
		); err != nil &&
			!os.IsNotExist(err) {

			return err
		}

		return nil
	}()

	openErr := l.openLocked()

	if rotateErr != nil {
		return rotateErr
	}

	return openErr
}

func (l *RotatingLog) Write(
	data []byte,
) (int, error) {

	l.mu.Lock()

	defer l.mu.Unlock()

	if l.closed {
		return 0, os.ErrClosed
	}

	if len(data) == 0 {
		return 0, nil
	}

	if int64(len(data)) > l.maxBytes {

		return 0, fmt.Errorf(
			"log record exceeds file size limit",
		)
	}

	if l.file == nil {

		if err := l.openLocked(); err != nil {
			return 0, err
		}
	}

	if l.size+int64(len(data)) > l.maxBytes {

		if err := l.rotateLocked(); err != nil {
			return 0, err
		}
	}

	n, err := l.file.Write(data)

	l.size += int64(n)

	if err == nil && n != len(data) {
		err = io.ErrShortWrite
	}

	return n, err
}

func (l *RotatingLog) Close() error {

	l.mu.Lock()

	defer l.mu.Unlock()

	if l.closed {
		return nil
	}

	l.closed = true

	if l.file == nil {
		return nil
	}

	err := l.file.Close()

	l.file = nil

	return err
}

// Preserve diagnostics if disk logging fails.
// Do not recursively call the standard logger here.

type resilientLogWriter struct {
	primary  io.Writer
	fallback io.Writer
}

func (w resilientLogWriter) Write(
	data []byte,
) (int, error) {

	n, err := w.primary.Write(data)

	if err == nil && n == len(data) {
		return n, nil
	}

	_, _ = fmt.Fprintln(
		w.fallback,
		"[WARN] Gateway file logging failed",
	)

	return w.fallback.Write(data)
}
