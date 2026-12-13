// Page images for the scan result, in plain JavaScript (no native library, so a deploy from any machine runs on Netlify).
import jpeg from "jpeg-js";
import { PNG } from "pngjs";

/** A PNG page image as a JPEG data URL, at most 1280 wide and 8000 tall (never enlarged), so a long page stays small. */
export function jpegDataUrl(png: Uint8Array, maxW = 1280, maxH = 8000): string {
  const src = PNG.sync.read(Buffer.from(png));
  const k = Math.min(1, maxW / src.width, maxH / src.height);
  const w = Math.max(1, Math.round(src.width * k)), h = Math.max(1, Math.round(src.height * k));
  const out = Buffer.alloc(w * h * 4);
  for (let y = 0; y < h; y++) {  // each output pixel is the average of the source pixels it covers
    const y0 = Math.floor(y * src.height / h), y1 = Math.max(y0 + 1, Math.floor((y + 1) * src.height / h));
    for (let x = 0; x < w; x++) {
      const x0 = Math.floor(x * src.width / w), x1 = Math.max(x0 + 1, Math.floor((x + 1) * src.width / w));
      let r = 0, g = 0, b = 0;
      for (let sy = y0; sy < y1; sy++) for (let sx = x0; sx < x1; sx++) {
        const i = (sy * src.width + sx) * 4;
        r += src.data[i]; g += src.data[i + 1]; b += src.data[i + 2];
      }
      const n = (y1 - y0) * (x1 - x0), o = (y * w + x) * 4;
      out[o] = r / n; out[o + 1] = g / n; out[o + 2] = b / n; out[o + 3] = 255;
    }
  }
  return "data:image/jpeg;base64," + jpeg.encode({ data: out, width: w, height: h }, 70).data.toString("base64");
}
