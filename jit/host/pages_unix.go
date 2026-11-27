//go:build linux || darwin

package host

import "syscall"

func allocate(n int) ([]byte, error) {
	return syscall.Mmap(-1, 0, n, syscall.PROT_READ|syscall.PROT_WRITE, syscall.MAP_ANON|syscall.MAP_PRIVATE)
}
func protect(p []byte) error { return syscall.Mprotect(p, syscall.PROT_READ|syscall.PROT_EXEC) }
func release(p []byte) error { return syscall.Munmap(p) }
