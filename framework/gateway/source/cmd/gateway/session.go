package main

import (
	"crypto/rand"
	"encoding/base64"
	"errors"
	"sync"
	"time"
)

const (
	sessionLifetime = 8 * time.Hour
	sessionIdle     = 30 * time.Minute
	maxSessions     = 128
)

type AppSession struct {
	Origin        string
	Authorization string
	CreatedAt     time.Time
	LastSeen      time.Time
}

type SessionStore struct {
	mu sync.Mutex

	sessions map[string]AppSession

	timers map[string]*time.Timer

	now func() time.Time
}

func newSessionStore() *SessionStore {
	return &SessionStore{
		sessions: make(map[string]AppSession),
		timers:   make(map[string]*time.Timer),
		now:      time.Now,
	}
}

func randomToken() (string, error) {
	data := make([]byte, 32)

	if _, err := rand.Read(data); err != nil {
		return "", err
	}

	return base64.RawURLEncoding.EncodeToString(data), nil
}

func sessionExpired(s AppSession, now time.Time) bool {
	return now.Sub(s.CreatedAt) >= sessionLifetime ||
		now.Sub(s.LastSeen) >= sessionIdle
}

func sessionRemaining(s AppSession, now time.Time) time.Duration {

	absolute := s.CreatedAt.Add(
		sessionLifetime,
	).Sub(now)

	idle := s.LastSeen.Add(
		sessionIdle,
	).Sub(now)

	if absolute < idle {
		return absolute
	}

	return idle
}

// removeLocked requires the caller to hold s.mu.
func (s *SessionStore) removeLocked(token string) {

	if timer, ok := s.timers[token]; ok {
		timer.Stop()
		delete(s.timers, token)
	}

	delete(s.sessions, token)
}

// pruneLocked removes expired sessions.
// The caller must hold s.mu.
func (s *SessionStore) pruneLocked(now time.Time) int {

	removed := 0

	for token, session := range s.sessions {

		if sessionExpired(session, now) {

			s.removeLocked(token)

			removed++
		}
	}

	return removed
}

func (s *SessionStore) pruneExpired() int {

	s.mu.Lock()
	defer s.mu.Unlock()

	return s.pruneLocked(s.now())
}

// A timer is created only when a session is created,
// or when its existing expiry timer needs rescheduling.
func (s *SessionStore) scheduleLocked(
	token string,
	delay time.Duration,
) {

	if delay <= 0 {

		s.removeLocked(token)

		return
	}

	if timer, ok := s.timers[token]; ok {
		timer.Stop()
	}

	s.timers[token] = time.AfterFunc(
		delay,
		func() {
			s.expireSession(token)
		},
	)
}

func (s *SessionStore) expireSession(token string) {

	s.mu.Lock()
	defer s.mu.Unlock()

	session, ok := s.sessions[token]

	if !ok {

		s.removeLocked(token)

		return
	}

	now := s.now()

	if sessionExpired(session, now) {

		s.removeLocked(token)

		return
	}

	// The session may have received activity
	// after its original timer was created.

	s.scheduleLocked(
		token,
		sessionRemaining(session, now),
	)
}

func (s *SessionStore) create(
	auth string,
) (string, error) {

	return s.createForOrigin(auth, "")
}

func (s *SessionStore) createForOrigin(
	auth string,
	origin string,
) (string, error) {

	token, err := randomToken()

	if err != nil {
		return "", err
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	now := s.now()

	s.pruneLocked(now)

	if len(s.sessions) >= maxSessions {

		return "", errors.New(
			"session capacity reached",
		)
	}

	if _, exists := s.sessions[token]; exists {

		return "", errors.New(
			"session token collision",
		)
	}

	session := AppSession{
		Origin:        origin,
		Authorization: auth,
		CreatedAt:     now,
		LastSeen:      now,
	}

	s.sessions[token] = session

	s.scheduleLocked(
		token,
		sessionRemaining(session, now),
	)

	return token, nil
}

func (s *SessionStore) get(
	token string,
) (AppSession, bool) {

	s.mu.Lock()
	defer s.mu.Unlock()

	session, ok := s.sessions[token]

	if !ok {
		return AppSession{}, false
	}

	now := s.now()

	if sessionExpired(session, now) {

		s.removeLocked(token)

		return AppSession{}, false
	}

	session.LastSeen = now

	s.sessions[token] = session

	return session, true
}

func (s *SessionStore) remove(token string) {

	s.mu.Lock()
	defer s.mu.Unlock()

	s.removeLocked(token)
}

func (s *SessionStore) clear() {

	s.mu.Lock()
	defer s.mu.Unlock()

	for token := range s.sessions {

		s.removeLocked(token)
	}
}

func (s *SessionStore) count() int {

	s.mu.Lock()
	defer s.mu.Unlock()

	return len(s.sessions)
}
