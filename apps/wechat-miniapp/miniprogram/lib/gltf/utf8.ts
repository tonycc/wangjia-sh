/** 手写 UTF-8 解码（不依赖 TextDecoder，小程序运行时更稳）。 */

export function decodeUtf8(u8: Uint8Array): string {
  let s = "";
  let i = 0;
  const n = u8.length;
  while (i < n) {
    const c = u8[i++];
    if (c < 0x80) {
      s += String.fromCharCode(c);
    } else if (c < 0xe0) {
      s += String.fromCharCode(((c & 0x1f) << 6) | (u8[i++] & 0x3f));
    } else if (c < 0xf0) {
      s += String.fromCharCode(
        ((c & 0x0f) << 12) | ((u8[i++] & 0x3f) << 6) | (u8[i++] & 0x3f),
      );
    } else {
      let cp = ((c & 0x07) << 18)
        | ((u8[i++] & 0x3f) << 12)
        | ((u8[i++] & 0x3f) << 6)
        | (u8[i++] & 0x3f);
      cp -= 0x10000;
      s += String.fromCharCode(0xd800 + (cp >> 10), 0xdc00 + (cp & 0x3ff));
    }
  }
  return s;
}
