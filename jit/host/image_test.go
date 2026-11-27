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

func TestPageRelocationCrossesPageBoundary(t *testing.T) {
	for _, tc := range []struct {
		place, target uint64
		want          uint32
	}{
		{0x1fff, 0x2001, 0xb0000003},
		{0x2001, 0x1fff, 0xf0ffffe3},
	} {
		w, err := arm64Page(0x90000003, 3, tc.place, tc.target)
		if err != nil || w != tc.want {
			t.Fatalf("%x: %x %v", tc.place, w, err)
		}
		lo, err := arm64Page(0x91000063, 4, tc.place, tc.target)
		if err != nil || lo != 0x91000063|uint32(tc.target&4095)<<10 {
			t.Fatalf("%x: %x %v", tc.target, lo, err)
		}
	}
	if _, err := arm64Page(0x90000000, 3, 0, 1<<32); err == nil {
		t.Fatal("accepted page displacement overflow")
	}
}

func TestPageOffset32ScalesTheLowAddressBits(t *testing.T) {
	const ldr = 0xb940036c
	w, err := arm64Page(ldr, 6, 0x1000, 0x4ffc)
	if err != nil || w != ldr|1023<<10 {
		t.Fatalf("load page offset %#x: %v", w, err)
	}
	if _, err = arm64Page(ldr, 6, 0, 0xffd); err == nil {
		t.Fatal("accepted an unaligned word")
	}
	if _, err = arm64Page(0x91000000, 6, 0, 0); err == nil {
		t.Fatal("accepted an ADD for a load relocation")
	}
}
