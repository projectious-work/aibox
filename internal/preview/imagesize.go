package preview

import "encoding/binary"

// PixelHeadBytes is how much of the head the pixel check reads (limits.unknownPixels: an unknown size is over the bound).
const PixelHeadBytes = 262144

// imagePixels reads the pixel count from the header bytes of a raster image. ok is false where the size is unknown
// (a format without a reader, a header that is not parsed within the bytes given, a zero side): an unknown size is
// treated as over the bound (PV-041). The product of two 32-bit sides cannot overflow uint64. It never decodes
// pixel data.
func imagePixels(head []byte, ext string) (px uint64, ok bool) {
	w, h, ok := imageDims(head, ext)
	if !ok || w == 0 || h == 0 {
		return 0, false
	}
	return uint64(w) * uint64(h), true
}

func imageDims(b []byte, ext string) (uint32, uint32, bool) {
	switch ext {
	case "png":
		if len(b) >= 24 && string(b[12:16]) == "IHDR" {
			return binary.BigEndian.Uint32(b[16:]), binary.BigEndian.Uint32(b[20:]), true
		}
	case "gif":
		if len(b) >= 10 {
			return uint32(binary.LittleEndian.Uint16(b[6:])), uint32(binary.LittleEndian.Uint16(b[8:])), true
		}
	case "bmp":
		if len(b) >= 26 {
			h := int64(int32(binary.LittleEndian.Uint32(b[22:])))
			if h < 0 {
				h = -h
			}
			return binary.LittleEndian.Uint32(b[18:]), uint32(h), true
		}
	case "jpg", "jpeg":
		i := 2
		for i+9 < len(b) {
			if b[i] != 0xFF {
				i++
				continue
			}
			m := b[i+1]
			if m == 0xFF || m == 0x00 { // fill byte, or a stuffed zero: not a marker, and not a length to skip by
				i++
				continue
			}
			if m >= 0xC0 && m <= 0xCF && m != 0xC4 && m != 0xC8 && m != 0xCC {
				return uint32(binary.BigEndian.Uint16(b[i+7:])), uint32(binary.BigEndian.Uint16(b[i+5:])), true
			}
			if m == 0xD8 || m == 0x01 || (m >= 0xD0 && m <= 0xD7) {
				i += 2
				continue
			}
			i += 2 + int(binary.BigEndian.Uint16(b[i+2:]))
		}
	case "webp":
		if len(b) >= 30 && string(b[12:16]) == "VP8X" {
			w := uint32(b[24]) | uint32(b[25])<<8 | uint32(b[26])<<16
			h := uint32(b[27]) | uint32(b[28])<<8 | uint32(b[29])<<16
			return w + 1, h + 1, true
		}
		if len(b) >= 30 && string(b[12:16]) == "VP8 " {
			return uint32(binary.LittleEndian.Uint16(b[26:]) & 0x3fff), uint32(binary.LittleEndian.Uint16(b[28:]) & 0x3fff), true
		}
		if len(b) >= 25 && string(b[12:16]) == "VP8L" {
			v := binary.LittleEndian.Uint32(b[21:])
			return v&0x3fff + 1, (v>>14)&0x3fff + 1, true
		}
	}
	return 0, 0, false
}
