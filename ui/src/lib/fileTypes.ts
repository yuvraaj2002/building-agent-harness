export const IMAGE_EXTENSIONS = new Set([
  "avif", "bmp", "gif", "ico", "jpeg", "jpg", "png", "svg", "webp",
]);

export function fileExtension(path: string) {
  const name = path.slice(path.lastIndexOf("/") + 1).toLowerCase();
  return name.includes(".") ? name.slice(name.lastIndexOf(".") + 1) : "";
}

export function isImagePath(path: string) {
  return IMAGE_EXTENSIONS.has(fileExtension(path));
}
