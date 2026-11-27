package host

import (
	"syscall"
	"unsafe"
)

var (
	kernel         = syscall.NewLazyDLL("kernel32.dll")
	virtualAlloc   = kernel.NewProc("VirtualAlloc")
	virtualProtect = kernel.NewProc("VirtualProtect")
	virtualFree    = kernel.NewProc("VirtualFree")
	flushProcess   = kernel.NewProc("FlushInstructionCache")
)

func allocate(n int) ([]byte, error) {
	p, _, err := virtualAlloc.Call(0, uintptr(n), 0x3000, 4)
	if p == 0 {
		return nil, err
	}
	return unsafe.Slice((*byte)(unsafe.Pointer(p)), n), nil
}
func protect(p []byte) error {
	base := uintptr(unsafe.Pointer(&p[0]))
	var old uint32
	if ok, _, err := virtualProtect.Call(base, uintptr(len(p)), 0x20, uintptr(unsafe.Pointer(&old))); ok == 0 {
		return err
	}
	if ok, _, err := flushProcess.Call(^uintptr(0), base, uintptr(len(p))); ok == 0 {
		return err
	}
	return nil
}
func release(p []byte) error {
	if ok, _, err := virtualFree.Call(uintptr(unsafe.Pointer(&p[0])), 0, 0x8000); ok == 0 {
		return err
	}
	return nil
}
