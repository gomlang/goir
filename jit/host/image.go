// Package host owns executable mappings for the optional GoIR JIT.
package host

import (
	"encoding/binary"
	"errors"
	"fmt"
	"runtime"
	"sync"
	"unsafe"
)

type Image struct {
	mu     sync.RWMutex
	region []byte
	words  int
}

type Relocation struct {
	Offset int
	Kind   uint8 // PC32, CALL26, absolute64, PAGE21, PAGEOFF12, JUMP26, PAGEOFF12 load32
	Symbol string
	Addend int64
}

// Link performs all writes while the mapping has read/write permission. It
// publishes the image only after cache synchronization and the transition to RX.
func Link(text []byte, words int, relocs []Relocation, symbols map[string]uintptr) (*Image, error) {
	if len(text) == 0 || len(text) > 16<<20 || words < 0 || words > 1<<20 || len(relocs) > 65535 {
		return nil, errors.New("invalid JIT image dimensions")
	}
	page, err := allocate(len(text))
	if err != nil {
		return nil, err
	}
	success := false
	defer func() {
		if !success {
			release(page)
		}
	}()
	copy(page, text)
	base := uintptr(unsafe.Pointer(&page[0]))
	for _, r := range relocs {
		width := 4
		if r.Kind == 2 {
			width = 8
		}
		if r.Offset < 0 || r.Offset > len(text)-width {
			return nil, errors.New("invalid relocation offset")
		}
		address, ok := symbols[r.Symbol]
		if !ok {
			return nil, fmt.Errorf("unresolved JIT symbol %q", r.Symbol)
		}
		field := page[r.Offset:]
		target := uint64(address) + uint64(r.Addend)
		if r.Addend >= 0 && target < uint64(address) || r.Addend < 0 && target > uint64(address) {
			return nil, errors.New("relocation address overflow")
		}
		distance := int64(target - uint64(base+uintptr(r.Offset)))
		switch r.Kind {
		case 0:
			if runtime.GOARCH != "amd64" || distance != int64(int32(distance)) {
				return nil, errors.New("PC32 relocation out of range")
			}
			binary.LittleEndian.PutUint32(field, uint32(distance))
		case 1, 5:
			if runtime.GOARCH != "arm64" || r.Offset&3 != 0 || distance&3 != 0 || distance < -(1<<27) || distance >= 1<<27 {
				return nil, errors.New("ARM64 branch relocation out of range")
			}
			binary.LittleEndian.PutUint32(field, binary.LittleEndian.Uint32(field)&0xfc000000|uint32(distance>>2)&0x03ffffff)
		case 3, 4, 6:
			if runtime.GOARCH != "arm64" || r.Offset&3 != 0 {
				return nil, errors.New("invalid ARM64 page relocation")
			}
			word, err := arm64Page(binary.LittleEndian.Uint32(field), r.Kind, uint64(base)+uint64(r.Offset), target)
			if err != nil {
				return nil, err
			}
			binary.LittleEndian.PutUint32(field, word)
		case 2:
			binary.LittleEndian.PutUint64(field, target)
		default:
			return nil, errors.New("unknown JIT relocation")
		}
	}
	flush(base, base+uintptr(len(text)))
	if err = protect(page); err != nil {
		return nil, err
	}
	success = true
	return &Image{region: page, words: words}, nil
}

func NewImage(arch, os string, text []byte, words int) (*Image, error) {
	if arch != runtime.GOARCH || os != runtime.GOOS {
		return nil, errors.New("JIT target differs from host")
	}
	return Link(text, words, nil, nil)
}

func (i *Image) Run(work []uint64) (uint64, error) {
	i.mu.RLock()
	defer i.mu.RUnlock()
	if len(i.region) == 0 || len(work) < i.words {
		return 0, errors.New("closed image or insufficient workspace")
	}
	status := invoke(uintptr(unsafe.Pointer(&i.region[0])), unsafe.SliceData(work))
	runtime.KeepAlive(work)
	return status, nil
}

func (i *Image) Close() error {
	i.mu.Lock()
	defer i.mu.Unlock()
	if i.region == nil {
		return nil
	}
	if err := release(i.region); err != nil {
		return err
	}
	i.region = nil
	return nil
}

func Platform() (string, string) { return runtime.GOOS, runtime.GOARCH }

// ARM64 ADRP encodes a signed 21-bit displacement in 4 KiB pages.
// Its paired ADD or scaled load encodes the offset within that page.
func arm64Page(word uint32, kind uint8, place, target uint64) (uint32, error) {
	if kind == 6 {
		if word&0xffc00000 != 0xb9400000 || target&3 != 0 {
			return 0, errors.New("PAGEOFF12L requires an aligned 32-bit load")
		}
		return word&0xffc003ff | uint32((target&4095)>>2)<<10, nil
	}
	if kind == 4 {
		if word&0xffc00000 != 0x91000000 {
			return 0, errors.New("PAGEOFF12 requires an unshifted ADD immediate")
		}
		return word&0xffc003ff | uint32(target&4095)<<10, nil
	}
	if word&0x9f000000 != 0x90000000 {
		return 0, errors.New("PAGE21 requires ADRP")
	}
	delta := int64(target>>12) - int64(place>>12)
	if delta < -(1<<20) || delta >= 1<<20 {
		return 0, errors.New("PAGE21 relocation out of range")
	}
	imm := uint32(delta)
	return word&0x9f00001f | (imm&3)<<29 | ((imm>>2)&0x7ffff)<<5, nil
}
