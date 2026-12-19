package preview

import "encoding/binary"

// imagePixels reads the pixel count from the header bytes of a raster image; 0 means unknown (PV-041). It never
// decodes pixel data.
func imagePixels(head []byte, ext string) int64 {
	w, h := imageDims(head, ext)
	return int64(w) * int64(h)
}

func imageDims(b []byte, ext string) (uint32, uint32) {
	switch ext {
	case "png":
		if len(b) >= 24 {
			return binary.BigEndian.Uint32(b[16:]), binary.BigEndian.Uint32(b[20:])
		}
	case "gif":
		if len(b) >= 10 {
			return uint32(binary.LittleEndian.Uint16(b[6:])), uint32(binary.LittleEndian.Uint16(b[8:]))
		}
	case "bmp":
		if len(b) >= 26 {
			h := int32(binary.LittleEndian.Uint32(b[22:]))
			if h < 0 {
				h = -h
			}
			return binary.LittleEndian.Uint32(b[18:]), uint32(h)
		}
	case "jpg", "jpeg":
		i := 2
		for i+9 < len(b) {
			if b[i] != 0xFF {
				i++
				continue
			}
			m := b[i+1]
			if m == 0xFF {
				i++
				continue
			}
			if m >= 0xC0 && m <= 0xCF && m != 0xC4 && m != 0xC8 && m != 0xCC {
				return uint32(binary.BigEndian.Uint16(b[i+7:])), uint32(binary.BigEndian.Uint16(b[i+5:]))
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
			return w + 1, h + 1
		}
		if len(b) >= 30 && string(b[12:16]) == "VP8 " {
			return uint32(binary.LittleEndian.Uint16(b[26:]) & 0x3fff), uint32(binary.LittleEndian.Uint16(b[28:]) & 0x3fff)
		}
		if len(b) >= 25 && string(b[12:16]) == "VP8L" {
			v := binary.LittleEndian.Uint32(b[21:])
			return v&0x3fff + 1, (v>>14)&0x3fff + 1
		}
	}
	return 0, 0
}
