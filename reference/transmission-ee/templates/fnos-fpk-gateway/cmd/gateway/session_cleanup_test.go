package main

import (
	"sync"
	"testing"
	"time"
)

func TestSessionExplicitCleanup(t *testing.T) {

	now := time.Now()

	store := newSessionStore()

	defer store.clear()

	store.now = func() time.Time {
		return now
	}

	token, err := store.create(
		"Basic test",
	)

	if err != nil {
		t.Fatal(err)
	}

	now = now.Add(
		sessionIdle + time.Second,
	)

	removed := store.pruneExpired()

	if removed != 1 {

		t.Fatalf(
			"expected 1 removed session, got %d",
			removed,
		)
	}

	if store.count() != 0 {

		t.Fatal("expired session remains stored")
	}

	if _, ok := store.get(token); ok {

		t.Fatal("expired session remains usable")
	}

	if len(store.timers) != 0 {

		t.Fatal("expired session timer remains stored")
	}
}

func TestSessionTimerCleanup(t *testing.T) {

	store := newSessionStore()

	defer store.clear()

	token, err := store.create(
		"Basic test",
	)

	if err != nil {
		t.Fatal(err)
	}

	store.mu.Lock()

	session := store.sessions[token]

	session.LastSeen = time.Now().Add(
		-sessionIdle - time.Second,
	)

	store.sessions[token] = session

	store.scheduleLocked(
		token,
		20*time.Millisecond,
	)

	store.mu.Unlock()

	deadline := time.Now().Add(
		2 * time.Second,
	)

	for time.Now().Before(deadline) {

		if store.count() == 0 {
			return
		}

		time.Sleep(
			10 * time.Millisecond,
		)
	}

	t.Fatal("expired session was not removed automatically")
}

func TestSessionTimerRespectsActivity(t *testing.T) {

	store := newSessionStore()

	defer store.clear()

	token, err := store.create(
		"Basic test",
	)

	if err != nil {
		t.Fatal(err)
	}

	store.expireSession(token)

	if store.count() != 1 {

		t.Fatal("active session removed prematurely")
	}

	if _, ok := store.get(token); !ok {

		t.Fatal("active session is no longer usable")
	}
}

func TestSessionRemoveCancelsTimer(t *testing.T) {

	store := newSessionStore()

	defer store.clear()

	token, err := store.create(
		"Basic test",
	)

	if err != nil {
		t.Fatal(err)
	}

	store.remove(token)

	if store.count() != 0 {

		t.Fatal("session remains after logout")
	}

	if len(store.timers) != 0 {

		t.Fatal("timer remains after logout")
	}
}

func TestSessionClearAll(t *testing.T) {

	store := newSessionStore()

	defer store.clear()

	for i := 0; i < 20; i++ {

		if _, err := store.create(
			"Basic test",
		); err != nil {

			t.Fatal(err)
		}
	}

	store.clear()

	if store.count() != 0 {

		t.Fatal("session store not cleared")
	}

	if len(store.timers) != 0 {

		t.Fatal("session timers not cleared")
	}
}

func TestSessionConcurrentAccess(t *testing.T) {

	store := newSessionStore()

	defer store.clear()

	var wg sync.WaitGroup

	for i := 0; i < 16; i++ {

		wg.Add(1)

		go func() {

			defer wg.Done()

			for j := 0; j < 50; j++ {

				token, err := store.createForOrigin(
					"Basic test",
					"https://nas.example.test",
				)

				if err != nil {

					t.Error(err)

					return
				}

				session, ok := store.get(token)

				if !ok ||
					session.Origin !=
						"https://nas.example.test" {

					t.Error("session data mismatch")

					return
				}

				store.remove(token)
			}
		}()
	}

	wg.Wait()

	if store.count() != 0 {

		t.Fatal("sessions leaked after concurrent access")
	}

	if len(store.timers) != 0 {

		t.Fatal("timers leaked after concurrent access")
	}
}
