package main

import (
	"net/http/httptest"
	"testing"
	"time"
)

func TestChallengeSingleUse(t *testing.T) {
	store := newChallengeStore()

	origin := "https://nas.example.test"

	token, ok := store.create(origin)

	if !ok {
		t.Fatal("challenge creation failed")
	}

	if !store.consume(token, origin) {
		t.Fatal("valid challenge rejected")
	}

	if store.consume(token, origin) {
		t.Fatal("challenge replay accepted")
	}
}

func TestChallengeExpired(t *testing.T) {
	store := newChallengeStore()

	token, ok := store.create("https://nas.example.test")

	if !ok {
		t.Fatal("challenge creation failed")
	}

	item := store.items[token]
	item.Expires = time.Now().Add(-time.Second)
	store.items[token] = item

	if store.consume(token, item.Origin) {
		t.Fatal("expired challenge accepted")
	}
}

func TestNullOriginSelection(t *testing.T) {
	cfg := Config{
		AllowHTTP: true,
		PublicOrigin: "http://192.168.100.9:5666," +
			"https://192.168.100.9:5667," +
			"https://fn.negg.cc:4443",
	}

	req := httptest.NewRequest("POST", "/", nil)

	req.Host = "192.168.100.9"

	req.Header.Set("Origin", "null")
	req.Header.Set("X-Forwarded-Proto", "http")

	if selectLoginOrigin(req, cfg) !=
		"http://192.168.100.9:5666" {

		t.Fatal("LAN origin selection failed")
	}

	req.Host = "fn.negg.cc"

	req.Header.Set("X-Forwarded-Proto", "https")
	req.Header.Set("X-Forwarded-Host", "fn.negg.cc:4443")

	if selectLoginOrigin(req, cfg) !=
		"https://fn.negg.cc:4443" {

		t.Fatal("HTTPS domain selection failed")
	}

	req.Header.Set("X-Forwarded-Host", "invalid.example:4443")

	if selectLoginOrigin(req, cfg) != "" {
		t.Fatal("unknown forwarded host accepted")
	}

	req.Header.Set("X-Forwarded-Host", "fn.negg.cc:4443")
	req.Header.Set("Sec-Fetch-Site", "cross-site")

	if selectLoginOrigin(req, cfg) != "" {
		t.Fatal("cross-site request accepted")
	}
}

func TestChallengeOriginBinding(t *testing.T) {
	store := newChallengeStore()

	token, ok := store.create("https://nas.example.test")

	if !ok {
		t.Fatal("challenge creation failed")
	}

	if store.consume(token, "https://invalid.example") {
		t.Fatal("cross-origin challenge accepted")
	}
}
