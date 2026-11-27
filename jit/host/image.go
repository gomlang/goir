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
	Kind   uint8 // 0: PC32, 1: CALL26, 2: absolute 64-bit address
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
		case 1:
			if runtime.GOARCH != "arm64" || r.Offset&3 != 0 || distance&3 != 0 || distance < -(1<<27) || distance >= 1<<27 {
				return nil, errors.New("CALL26 relocation out of range")
			}
			binary.LittleEndian.PutUint32(field, binary.LittleEndian.Uint32(field)&0xfc000000|uint32(distance>>2)&0x03ffffff)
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
