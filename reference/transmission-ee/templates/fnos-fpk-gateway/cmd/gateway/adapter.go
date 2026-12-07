package main

import (
	"fmt"
	"net/http"
)

type Adapter interface {
	Name() string
	AllowPath(string) bool
	PrepareRequest(*http.Request) error
}

type GenericAdapter struct{}

func (GenericAdapter) Name() string {
	return "generic"
}

func (GenericAdapter) AllowPath(p string) bool {
	return safePath(p)
}

func (GenericAdapter) PrepareRequest(
	r *http.Request,
) error {
	return nil
}

func getAdapter(name string) (Adapter, error) {
	switch name {

	case "", "generic":
		return GenericAdapter{}, nil

	case "transmission":
		return TransmissionAdapter{}, nil

	default:
		return nil, fmt.Errorf(
			"unsupported adapter: %s",
			name,
		)
	}
}
