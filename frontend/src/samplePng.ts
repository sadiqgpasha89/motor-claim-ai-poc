// Builds a small but structurally valid PNG (signature, IHDR, tEXt, IDAT, IEND with correct CRCs) for the demo's
// "attach sample documents" button. The server rejects corrupt images, so random bytes behind a PNG header no longer pass.
// A random tEXt comment keeps every file's SHA-256 unique, as real photos are.

function crc32(bytes: Uint8Array): number {
  let crc = 0xffffffff;
  for (const b of bytes) {
    crc ^= b;
    for (let k = 0; k < 8; k++) crc = crc & 1 ? (crc >>> 1) ^ 0xedb88320 : crc >>> 1;
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function adler32(bytes: Uint8Array): number {
  let a = 1, b = 0;
  for (const x of bytes) { a = (a + x) % 65521; b = (b + a) % 65521; }
  return ((b << 16) | a) >>> 0;
}

function u32(n: number): number[] { return [(n >>> 24) & 255, (n >>> 16) & 255, (n >>> 8) & 255, n & 255]; }

function concat(...parts: (Uint8Array | number[])[]): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) { out.set(p, at); at += p.length; }
  return out;
}

function chunk(type: string, data: Uint8Array): Uint8Array<ArrayBuffer> {
  const body = concat(Array.from(type, (c) => c.charCodeAt(0)), data);
  return concat(u32(data.length), body, u32(crc32(body)));
}

export function samplePng(): Uint8Array<ArrayBuffer> {
  const [r, g, b] = [0, 1, 2].map(() => 90 + Math.floor(Math.random() * 120));
  const raw = Uint8Array.from([0, r, g, b]); // one filter byte + one RGB pixel
  const stored = concat([0x78, 0x01, 0x01, raw.length, 0, ~raw.length & 255, 0xff], raw, u32(adler32(raw))); // zlib, one stored block
  const comment = Array.from(`Comment\0${crypto.randomUUID()}`, (c) => c.charCodeAt(0));
  return concat(
    [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a],
    chunk("IHDR", Uint8Array.from([...u32(1), ...u32(1), 8, 2, 0, 0, 0])),
    chunk("tEXt", Uint8Array.from(comment)),
    chunk("IDAT", stored),
    chunk("IEND", new Uint8Array(0)),
  );
}
