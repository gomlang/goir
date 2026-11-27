package generated

import (
	"math"
	"math/bits"
	"math/rand/v2"
	"testing"
)

func checkInteger[T ~int8 | ~int16 | ~int32 | ~int64](t *testing.T, seed, x, y uint64, width int,
	rotate func(T, T) (T, T, T, T, T, T), count func(T) (T, T, T, T, T, T, T), swap func(T) (T, T, T, T)) {
	t.Helper()
	mask := ^uint64(0) >> (64 - width)
	x &= mask
	// Repeat the width-bit word so a 64-bit rotate wraps at the scalar width.
	repeated := x
	for n := width; n < 64; n *= 2 {
		repeated |= repeated << n
	}
	left, leftMinusOne, oneLeft, right, rightMinusOne, oneRight := rotate(T(x), T(y))
	highBit := T(uint64(1) << (width - 1))
	if left != T(bits.RotateLeft64(repeated, int(y))) || right != T(bits.RotateLeft64(repeated, -int(y))) ||
		leftMinusOne != T(bits.RotateLeft64(repeated, -1)) || rightMinusOne != T(bits.RotateLeft64(repeated, 1)) || oneLeft != highBit || oneRight != 2 {
		t.Fatalf("seed %d i%d rotate %#x count %#x", seed, width, x, y)
	}
	clz, czero, ctz, tzero, pop, pzero, kept := count(T(x))
	if clz != T(bits.LeadingZeros64(x)-(64-width)) || ctz != T(min(width, bits.TrailingZeros64(x))) ||
		pop != T(bits.OnesCount64(x)) || czero != T(width) || tzero != T(width) || pzero != 0 || kept != T(x) {
		t.Fatalf("seed %d i%d counts %#x", seed, width, x)
	}
	swapped, twice, constant, input := swap(T(x))
	if swapped != T(bits.ReverseBytes64(x)>>(64-width)) || twice != T(x) || input != T(x) ||
		constant != T(bits.ReverseBytes64(128)>>(64-width)) {
		t.Fatalf("seed %d i%d swap %#x", seed, width, x)
	}
}

func checkFloats[T ~float32 | ~float64](t *testing.T, seed uint64, x, y T, got []T) {
	t.Helper()
	a := float64(x)
	want := []T{x + y, x - y, x * y, x / y, min(x, y), max(x, y), -x, T(math.Abs(a)), T(math.Sqrt(a)), T(math.Floor(a)), T(math.Ceil(a)), T(math.Trunc(a)), T(math.RoundToEven(a))}
	for i, w := range want {
		g := float64(got[i])
		if math.Float64bits(g) != math.Float64bits(float64(w)) && !(math.IsNaN(g) && math.IsNaN(float64(w))) {
			t.Fatalf("seed %d %T op %d x=%x y=%x got=%x want=%x", seed, x, i, math.Float64bits(a), math.Float64bits(float64(y)), math.Float64bits(g), math.Float64bits(float64(w)))
		}
	}
}

func TestTenThousandScalarSeeds(t *testing.T) {
	edge64 := []uint64{0, 1, 1 << 63, 1<<63 | 1, 0x7ff0000000000000, 0xfff0000000000000, 0x7ff0000000000001, 0xfff8000000000042}
	edge32 := []uint32{0, 1, 1 << 31, 1<<31 | 1, 0x7f800000, 0xff800000, 0x7f800001, 0xffc00042}
	for seed := uint64(0); seed < 10000; seed++ {
		rng := rand.New(rand.NewPCG(seed, 0x9e3779b97f4a7c15))
		x, y := rng.Uint64(), rng.Uint64()
		f, g := math.Float64frombits(x), math.Float64frombits(y)
		u, v := math.Float32frombits(uint32(x)), math.Float32frombits(uint32(y))
		if seed < 64 {
			i, j := seed/8, seed%8
			x, y = edge64[i], edge64[j]
			f, g = math.Float64frombits(x), math.Float64frombits(y)
			u, v = math.Float32frombits(edge32[i]), math.Float32frombits(edge32[j])
		}
		checkInteger(t, seed, x, y, 8, Rotate8, Count8, Swap8)
		checkInteger(t, seed, x, y, 16, Rotate16, Count16, Swap16)
		checkInteger(t, seed, x, y, 32, Rotate32, Count32, Swap32)
		checkInteger(t, seed, x, y, 64, Rotate64, Count64, Swap64)
		pick := seed&1 == 0
		sum, diff, prod, quot, lo, hi, eq, ne, lt, le, selected := Floating(f, g, pick)
		neg, abs, sqrt, floor, ceil, trunc, even := FloatUnary(f)
		checkFloats(t, seed, f, g, []float64{sum, diff, prod, quot, lo, hi, neg, abs, sqrt, floor, ceil, trunc, even})
		expected := g
		if pick {
			expected = f
		}
		if eq != (f == g) || ne != (f != g) || lt != (f < g) || le != (f <= g) || math.Float64bits(selected) != math.Float64bits(expected) {
			t.Fatalf("seed %d f64 compare/select", seed)
		}
		add32, sub32, mul32, div32, min32, max32, neg32, abs32, sqrt32, floor32, ceil32, trunc32, even32,
			select32, signed32, unsigned32, raw, promoted, _, _, less, demoted := SinglePrecision(u, v, int64(x))
		checkFloats(t, seed, u, v, []float32{add32, sub32, mul32, div32, min32, max32, neg32, abs32, sqrt32, floor32, ceil32, trunc32, even32})
		expected32 := v
		if u < v {
			expected32 = u
		}
		if less != (u < v) || math.Float32bits(select32) != math.Float32bits(expected32) || signed32 != float32(int64(x)) || unsigned32 != float32(x) || uint32(raw) != math.Float32bits(u) ||
			!(math.Float64bits(promoted) == math.Float64bits(float64(u)) || math.IsNaN(promoted) && math.IsNaN(float64(u))) ||
			!(math.Float32bits(demoted) == math.Float32bits(float32(f)) || math.IsNaN(float64(demoted)) && math.IsNaN(f)) {
			t.Fatalf("seed %d f32 compare/select/convert", seed)
		}
	}
}
