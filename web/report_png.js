/* Embedded in the offline report. Only a freshly encoded raster leaves this function. */
async function readMethodPNG(file) {
  'use strict';
  const invalid = '无法识别这张图片，请选择完整的静态 PNG 文件。';
  const tooLarge = 'PNG 文件不能超过 8 MiB，请压缩后再导入。';
  const decodeError = '图片解码失败，请重新导出为静态 PNG 后再试。';
  const renderError = '浏览器无法处理这张图片，请降低分辨率后再试。';
  const maxBytes = 8 * 1024 * 1024;
  if (!file || !Number.isSafeInteger(file.size) || file.size < 57) throw new Error(invalid);
  if (file.size > maxBytes) throw new Error(tooLarge);

  let buffer;
  try {
    buffer = await file.arrayBuffer();
  } catch {
    throw new Error('无法读取文件，请重新选择本机上的 PNG 图片。');
  }
  const view = new DataView(buffer);
  const bytes = new Uint8Array(buffer);
  if (bytes.length !== file.size || view.getUint32(0) !== 0x89504e47 || view.getUint32(4) !== 0x0d0a1a0a ||
      view.getUint32(8) !== 13 || view.getUint32(12) !== 0x49484452) throw new Error(invalid);

  // Check the actual IHDR before allocating a decoder or a canvas.
  const width = view.getUint32(16);
  const height = view.getUint32(20);
  const depth = bytes[24];
  const color = bytes[25];
  const depths = { 0: [1, 2, 4, 8, 16], 2: [8, 16], 3: [1, 2, 4, 8], 4: [8, 16], 6: [8, 16] };
  if (!width || !height || !depths[color]?.includes(depth) || bytes[26] || bytes[27] || bytes[28] > 1) {
    throw new Error(invalid);
  }
  if (width > 8192 || height > 8192 || width * height > 16000000) {
    throw new Error('图片过大，请将宽高分别控制在 8192 像素以内，总像素不超过 1600 万。');
  }
  if (width / height < 1.2 || width / height > 4.5) {
    throw new Error('请选择横向方法图，宽高比需在 1.2 到 4.5 之间。');
  }

  // Check chunk boundaries and CRCs, then compact in place. Keep pixel data,
  // palette and transparency only. The decoder never sees EXIF, text or ICC.
  const crcTable = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let code = i;
    for (let bit = 0; bit < 8; bit++) code = (code >>> 1) ^ ((code & 1) ? 0xedb88320 : 0);
    crcTable[i] = code;
  }
  let write = 8;
  let paletteSize = 0;
  let transparent = false;
  let dataStarted = false;
  let dataEnded = false;
  let dataBytes = 0;
  let complete = false;
  for (let pos = 8; pos < bytes.length;) {
    if (pos + 12 > bytes.length) throw new Error(invalid);
    const length = view.getUint32(pos);
    const end = pos + 12 + length;
    if (end > bytes.length) throw new Error(invalid);
    const type = String.fromCharCode(bytes[pos + 4], bytes[pos + 5], bytes[pos + 6], bytes[pos + 7]);
    if (!/^[a-zA-Z]{2}[A-Z][a-zA-Z]$/.test(type)) throw new Error(invalid);
    if (type === 'acTL' || type === 'fcTL' || type === 'fdAT') {
      throw new Error('暂不支持动画 PNG，请先将所需画面导出为静态 PNG。');
    }
    let crc = 0xffffffff;
    for (let i = pos + 4; i < end - 4; i++) crc = crcTable[(crc ^ bytes[i]) & 255] ^ (crc >>> 8);
    if ((~crc >>> 0) !== view.getUint32(end - 4)) throw new Error(invalid);

    let keep = true;
    if (dataStarted && type !== 'IDAT') dataEnded = true;
    if (type === 'IHDR') {
      if (pos !== 8) throw new Error(invalid);
    } else if (type === 'PLTE') {
      if (paletteSize || dataStarted || transparent || color === 0 || color === 4 ||
          !length || length % 3 || length > 768 || (color === 3 && length / 3 > 2 ** depth)) {
        throw new Error(invalid);
      }
      paletteSize = length / 3;
    } else if (type === 'tRNS') {
      const valid = (color === 0 && length === 2) || (color === 2 && length === 6) ||
        (color === 3 && length > 0 && length <= paletteSize);
      if (!valid || transparent || dataStarted) throw new Error(invalid);
      transparent = true;
    } else if (type === 'IDAT') {
      if (dataEnded || (color === 3 && !paletteSize)) throw new Error(invalid);
      dataStarted = true;
      dataBytes += length;
    } else if (type === 'IEND') {
      if (length || !dataBytes || end !== bytes.length) throw new Error(invalid);
      complete = true;
    } else {
      if (!(bytes[pos + 4] & 32)) throw new Error(invalid); // Unknown critical chunk.
      keep = false;
    }
    if (keep) {
      if (write !== pos) bytes.copyWithin(write, pos, end);
      write += end - pos;
    }
    pos = end;
  }
  if (!complete) throw new Error(invalid);

  function dataURL(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = reader.onabort = () => reject(new Error(renderError));
      reader.onload = () => resolve(reader.result);
      reader.readAsDataURL(blob);
    });
  }

  // The report CSP permits data: images but not blob: URLs. Older WebKit
  // versions without createImageBitmap can decode the sanitized PNG as data:.
  const png = new Blob([bytes.subarray(0, write)], { type: 'image/png' });
  let image;
  try {
    if (typeof createImageBitmap === 'function') {
      image = await createImageBitmap(png);
    } else {
      image = new Image();
      image.src = await dataURL(png);
      await image.decode();
    }
  } catch {
    throw new Error(decodeError);
  }
  const canvas = document.createElement('canvas');
  let output;
  try {
    try {
      if (image.width !== width || image.height !== height) throw new Error(renderError);
      const scale = Math.min(1, 3600 / width);
      canvas.width = Math.round(width * scale);
      canvas.height = Math.round(height * scale);
      const ctx = canvas.getContext('2d');
      if (!ctx) throw new Error(renderError);
      ctx.imageSmoothingQuality = 'high';
      ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    } finally {
      // Release the original full-resolution raster before encoding a copy.
      image.close?.();
      image.removeAttribute?.('src');
    }
    output = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
    if (!output || !output.size || output.type !== 'image/png') throw new Error(renderError);
  } catch {
    throw new Error(renderError);
  } finally {
    canvas.width = canvas.height = 0;
  }
  return dataURL(output);
}
