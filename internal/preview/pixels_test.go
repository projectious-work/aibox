package preview

import (
	"encoding/binary"
	"testing"
)

// M10: an overflowing, unreadable or unknown size is over the bound (limits.unknownPixels).
func TestPixelSizeUnknownOrHugeIsOverTheBound(t *testing.T) {
	max := uint64(Load().Limits.MaxPixels)
	over := func(head []byte, ext string) bool {
		px, ok := imagePixels(head, ext)
		return !ok || px > max
	}
	png := []byte("\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\xff\xff\xff\xff\xff\xff\xff\xff")
	if !over(png, "png") {
		t.Fatal("0xFFFFFFFF x 0xFFFFFFFF passed")
	}
	// a JPEG with a 60 KB APP1 segment before SOF: found within PixelHeadBytes, over the bound
	seg := make([]byte, 60000)
	jpg := []byte{0xFF, 0xD8, 0xFF, 0xE1}
	jpg = binary.BigEndian.AppendUint16(jpg, uint16(len(seg)+2))
	jpg = append(jpg, seg...)
	jpg = append(jpg, 0xFF, 0xC0, 0, 17, 8, 0x75, 0x30, 0x75, 0x30, 3, 1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1)
	if px, ok := imagePixels(jpg, "jpg"); !ok || px != 900000000 {
		t.Fatalf("jpeg with a big APP1: %d %v", px, ok)
	}
	// the same header cut before SOF is unknown, and unknown is over the bound
	if !over(jpg[:30000], "jpg") {
		t.Fatal("a JPEG whose SOF lies beyond the bytes read passed")
	}
	if !over([]byte("II*\x00"), "tiff") {
		t.Fatal("TIFF (no size reader) passed")
	}
	if !over([]byte("\x89PNG\r\n\x1a\n\x00\x00\x00\rXXXX\x00\x00\x00\x01\x00\x00\x00\x01"), "png") {
		t.Fatal("a PNG without IHDR passed")
	}
	if over(append([]byte("\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"), 0, 0, 0, 10, 0, 0, 0, 10), "png") {
		t.Fatal("a small PNG refused")
	}
}
