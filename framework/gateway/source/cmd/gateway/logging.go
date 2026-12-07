package main

import (
	"log"
	"sync/atomic"
)

var debugEnabled atomic.Bool

func setDebugLogging(enabled bool) {
	debugEnabled.Store(enabled)
}

func debugLog(format string, args ...any) {
	if debugEnabled.Load() {
		log.Printf("[DEBUG] "+format, args...)
	}
}

func infoLog(format string, args ...any) {
	log.Printf("[INFO] "+format, args...)
}

func warnLog(format string, args ...any) {
	log.Printf("[WARN] "+format, args...)
}
