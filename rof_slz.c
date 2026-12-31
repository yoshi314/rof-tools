/* Optional fast path for rof_slz.py.  Build: make slz
   Decodes one block. out = whole output buffer, pos = where this block starts, end = where it must stop.
   Returns bytes of input consumed, or a negative error. *outp receives the final position. */
#include <stdint.h>
#include <stddef.h>
#include <string.h>
typedef uint8_t u8;
#define NEED(n) do { if ((size_t)(e - s) < (size_t)(n)) return -1; } while (0)

long slz_block(int mode, const u8 *in, size_t n, u8 *out, size_t pos, size_t end, size_t *outp)
{
    const u8 *s = in, *e = in + n;
    size_t o = pos, i;
    unsigned fl = 0;
    int bits = 0;
    if (mode == 3) {
        for (;;) {
            if (!bits) { NEED(2); fl = s[0] | s[1] << 8; s += 2; bits = 16; }
            NEED(2);
            unsigned v = s[0] | s[1] << 8; s += 2;
            if (fl & 1) {
                if (end - o < 2) return -2;
                out[o++] = v; out[o++] = v >> 8;
            } else {
                size_t dist = (size_t)(v & 0xFFF) * 2, len = ((v >> 12) + 2) * 2;
                if (!dist) break;
                if (dist > o) return -3;
                if (len > end - o) return -2;
                for (i = 0; i < len; i++, o++) out[o] = out[o - dist];
            }
            fl >>= 1; bits--;
        }
    } else if (mode == 1 || mode == 2) {
        while (mode == 1 || o < end) {
            if (!bits) { NEED(1); fl = *s++; bits = 8; }
            if (fl & 1) {
                NEED(1);
                if (o >= end) return -2;
                out[o++] = *s++;
            } else {
                NEED(2);
                size_t dist = s[0] | (s[1] & 15) << 8, len = s[1] >> 4;
                s += 2;
                if (mode == 2 && len == 15) {
                    u8 v;
                    if (dist < 0x100) { NEED(1); len = dist + 0x13; v = *s++; }
                    else { len = (dist >> 8) + 3; v = dist; }
                    if (len > end - o) return -2;
                    memset(out + o, v, len); o += len;
                } else {
                    len += 3;
                    if (!dist) { if (mode == 1) break; return -3; }
                    if (dist > o) return -3;
                    if (len > end - o) return -2;
                    for (i = 0; i < len; i++, o++) out[o] = out[o - dist];
                }
            }
            fl >>= 1; bits--;
        }
    } else return -4;
    *outp = o;
    return s - in;
}
