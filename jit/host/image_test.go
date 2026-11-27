package host

import (
	"encoding/binary"
	"runtime"
	"testing"
)

func TestLinkAndInvoke(t *testing.T) {
	code := []byte{0xb8, 42, 0, 0, 0, 0xc3}
	if runtime.GOARCH == "arm64" {
		code = []byte{0x40, 0x05, 0x80, 0xd2, 0xc0, 0x03, 0x5f, 0xd6}
	}
	offset := len(code)
	code = append(code, make([]byte, 8)...)
	i, err := Link(code, 1, []Relocation{{Offset: offset, Kind: 2, Symbol: "value", Addend: 1}}, map[string]uintptr{"value": 41})
	if err != nil {
		t.Fatal(err)
	}
	defer i.Close()
	if got := binary.LittleEndian.Uint64(i.region[offset:]); got != 42 {
		t.Fatal(got)
	}
	if _, err = i.Run(nil); err == nil {
		t.Fatal("accepted short workspace")
	}
	if got, err := i.Run([]uint64{0}); err != nil || got != 42 {
		t.Fatal(got, err)
	}
	if err = i.Close(); err != nil {
		t.Fatal(err)
	}
	if _, err = i.Run([]uint64{0}); err == nil {
		t.Fatal("closed image was executable")
	}
	if _, err = Link(code, 0, []Relocation{{Offset: len(code), Kind: 2, Symbol: "missing"}}, nil); err == nil {
		t.Fatal("accepted invalid patch")
	}
}
