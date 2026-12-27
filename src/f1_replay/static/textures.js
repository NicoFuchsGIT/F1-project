/** Gemalte Oberflächen. Alles entsteht im Browser, es gibt keine Bilddateien. */
import * as THREE from "three";
import { element } from "./format.js";

export function canvasTexture(width, height, paint, { repeat = true } = {}) {
  const canvas = element("canvas", { width, height });
  paint(canvas.getContext("2d"), width, height);
  const texture = new THREE.CanvasTexture(canvas);
  texture.anisotropy = 16;
  texture.colorSpace = THREE.SRGBColorSpace;
  if (repeat) texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  return texture;
}

/** Feine Körnung aus hellen und dunklen Punkten, bei jedem Aufruf gleich. */
export function grain(ctx, width, height, count, size = 2, strength = 0.08) {
  let seed = 7;
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < count; i++) {
    ctx.fillStyle = `rgb(${random() > 0.5 ? "255 255 255" : "0 0 0"} / ${strength})`;
    ctx.fillRect(random() * width, random() * height, size, size);
  }
}
