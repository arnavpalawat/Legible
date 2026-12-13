import assert from "node:assert/strict";
import { test } from "node:test";
import jpeg from "jpeg-js";
import { PNG } from "pngjs";
import { jpegDataUrl } from "../src/image.ts";

const png = (width: number, height: number) => { const p = new PNG({ width, height }); p.data.fill(200); return PNG.sync.write(p); };
const size = (url: string) => { const d = jpeg.decode(Buffer.from(url.split(",")[1], "base64")); return [d.width, d.height]; };

test("a page image becomes a JPEG at most 1280 wide and 8000 tall, never enlarged", () => {
  assert.ok(jpegDataUrl(png(10, 10)).startsWith("data:image/jpeg;base64,"));
  assert.deepEqual(size(jpegDataUrl(png(2560, 400))), [1280, 200]);
  assert.deepEqual(size(jpegDataUrl(png(1280, 16000))), [640, 8000]);
  assert.deepEqual(size(jpegDataUrl(png(300, 200))), [300, 200]);
});
