//go:build amd64 || arm64

package host

//go:noescape
func invoke(entry uintptr, words *uint64) uint64
func flush(start, end uintptr)
