package main

import (
	"testing"
	"time"
)

func TestSessionCreateRemove(t *testing.T) {

	store := newSessionStore()

	token, err := store.create(
		"Basic temporary-test-credentials",
	)

	if err != nil {
		t.Fatal(err)
	}

	if len(token) != 43 {
		t.Fatal("unexpected token length")
	}

	if _, ok := store.get(token); !ok {
		t.Fatal("session not found")
	}

	store.remove(token)

	if _, ok := store.get(token); ok {
		t.Fatal("deleted session remains valid")
	}
}

func TestSessionIdleExpiry(t *testing.T) {

	now := time.Now()

	store := newSessionStore()

	store.now = func() time.Time {
		return now
	}

	token, err := store.create("Basic test")

	if err != nil {
		t.Fatal(err)
	}

	now = now.Add(sessionIdle)

	if _, ok := store.get(token); ok {
		t.Fatal("idle session did not expire")
	}
}

func TestSessionAbsoluteExpiry(t *testing.T) {

	now := time.Now()

	store := newSessionStore()

	store.now = func() time.Time {
		return now
	}

	token, err := store.create("Basic test")

	if err != nil {
		t.Fatal(err)
	}

	for i := 0; i < 31; i++ {

		now = now.Add(15 * time.Minute)

		if _, ok := store.get(token); !ok {
			t.Fatal("session expired too early")
		}
	}

	now = now.Add(15 * time.Minute)

	if _, ok := store.get(token); ok {
		t.Fatal("absolute expiry failed")
	}
}

func TestSessionCapacity(t *testing.T) {

	store := newSessionStore()

	for i := 0; i < maxSessions; i++ {

		if _, err := store.create(
			"Basic test",
		); err != nil {

			t.Fatal(err)
		}
	}

	if _, err := store.create(
		"Basic test",
	); err == nil {

		t.Fatal("session capacity limit failed")
	}
}

func TestSecureOrigin(t *testing.T) {

	if validatePublicOrigin(
		"https://nas.example.com",
		false,
	) != nil {
		t.Fatal("valid HTTPS origin rejected")
	}

	if validatePublicOrigin(
		"http://192.0.2.10:8000",
		false,
	) == nil {
		t.Fatal("insecure origin accepted")
	}

	if validatePublicOrigin(
		"http://127.0.0.1:8000",
		true,
	) != nil {
		t.Fatal("explicit local HTTP test rejected")
	}

	if validatePublicOrigin(
		"https://nas.example.com/path",
		false,
	) == nil {
		t.Fatal("origin path incorrectly accepted")
	}
}

func TestLoginLimiter(t *testing.T) {

	limiter := &LoginLimiter{}

	for i := 0; i < 5; i++ {
		if !limiter.allow() {
			t.Fatal("login limited prematurely")
		}
	}

	if limiter.allow() {
		t.Fatal("login limit not enforced")
	}
}
