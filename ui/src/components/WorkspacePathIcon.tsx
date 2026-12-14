import defaultFile from "@iconify-icons/vscode-icons/default-file";
import defaultFolder from "@iconify-icons/vscode-icons/default-folder";
import audio from "@iconify-icons/vscode-icons/file-type-audio";
import c from "@iconify-icons/vscode-icons/file-type-c";
import cpp from "@iconify-icons/vscode-icons/file-type-cpp";
import csharp from "@iconify-icons/vscode-icons/file-type-csharp";
import css from "@iconify-icons/vscode-icons/file-type-css";
import docker from "@iconify-icons/vscode-icons/file-type-docker";
import excel from "@iconify-icons/vscode-icons/file-type-excel";
import git from "@iconify-icons/vscode-icons/file-type-git";
import go from "@iconify-icons/vscode-icons/file-type-go";
import html from "@iconify-icons/vscode-icons/file-type-html";
import image from "@iconify-icons/vscode-icons/file-type-image";
import java from "@iconify-icons/vscode-icons/file-type-java";
import javascript from "@iconify-icons/vscode-icons/file-type-js-official";
import json from "@iconify-icons/vscode-icons/file-type-json";
import jupyter from "@iconify-icons/vscode-icons/file-type-jupyter";
import kotlin from "@iconify-icons/vscode-icons/file-type-kotlin";
import lua from "@iconify-icons/vscode-icons/file-type-lua";
import makefile from "@iconify-icons/vscode-icons/file-type-makefile";
import markdown from "@iconify-icons/vscode-icons/file-type-markdown";
import npm from "@iconify-icons/vscode-icons/file-type-npm";
import pdf from "@iconify-icons/vscode-icons/file-type-pdf";
import php from "@iconify-icons/vscode-icons/file-type-php";
import powershell from "@iconify-icons/vscode-icons/file-type-powershell";
import python from "@iconify-icons/vscode-icons/file-type-python";
import reactjs from "@iconify-icons/vscode-icons/file-type-reactjs";
import reactts from "@iconify-icons/vscode-icons/file-type-reactts";
import ruby from "@iconify-icons/vscode-icons/file-type-ruby";
import rust from "@iconify-icons/vscode-icons/file-type-rust";
import scss from "@iconify-icons/vscode-icons/file-type-scss";
import shell from "@iconify-icons/vscode-icons/file-type-shell";
import sql from "@iconify-icons/vscode-icons/file-type-sql";
import svelte from "@iconify-icons/vscode-icons/file-type-svelte";
import swift from "@iconify-icons/vscode-icons/file-type-swift";
import terraform from "@iconify-icons/vscode-icons/file-type-terraform";
import text from "@iconify-icons/vscode-icons/file-type-text";
import toml from "@iconify-icons/vscode-icons/file-type-toml";
import typescript from "@iconify-icons/vscode-icons/file-type-typescript";
import video from "@iconify-icons/vscode-icons/file-type-video";
import vue from "@iconify-icons/vscode-icons/file-type-vue";
import xml from "@iconify-icons/vscode-icons/file-type-xml";
import yaml from "@iconify-icons/vscode-icons/file-type-yaml";
import zip from "@iconify-icons/vscode-icons/file-type-zip";

const iconsByName = new Map(Object.entries({
  ".dockerignore": docker,
  ".gitattributes": git,
  ".gitignore": git,
  dockerfile: docker,
  gemfile: ruby,
  gnumakefile: makefile,
  makefile,
  "package-lock.json": npm,
  "package.json": npm,
}));

const iconsByExtension = new Map(Object.entries({
  py: python, pyi: python, pyw: python,
  java, class: java, jar: java, kt: kotlin, kts: kotlin, swift,
  js: javascript, cjs: javascript, mjs: javascript, jsx: reactjs,
  ts: typescript, cts: typescript, mts: typescript, tsx: reactts,
  c, h: c, cc: cpp, cpp, cxx: cpp, hh: cpp, hpp: cpp, cs: csharp,
  go, rs: rust, rb: ruby, php, lua, tf: terraform, tfvars: terraform,
  bash: shell, fish: shell, sh: shell, zsh: shell, ps1: powershell,
  html, htm: html, css, less: css, sass: scss, scss, svelte, vue,
  json, jsonc: json, yaml, yml: yaml, toml, xml, sql,
  md: markdown, markdown, mdown: markdown, mdx: markdown, mkd: markdown,
  txt: text, text, log: text, pdf, ipynb: jupyter,
  csv: excel, tsv: excel, xls: excel, xlsx: excel,
  avif: image, gif: image, ico: image, jpeg: image, jpg: image,
  png: image, svg: image, webp: image,
  aac: audio, flac: audio, mp3: audio, ogg: audio, wav: audio,
  avi: video, mov: video, mp4: video, webm: video,
  "7z": zip, gz: zip, rar: zip, tar: zip, zip,
}));

const iconSources = new Map<typeof defaultFile, string>();

function iconSource(icon: typeof defaultFile) {
  const existing = iconSources.get(icon);
  if (existing) return existing;
  const viewBox = [icon.left ?? 0, icon.top ?? 0, icon.width ?? 16, icon.height ?? 16].join(" ");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox}">${icon.body}</svg>`;
  const source = `data:image/svg+xml,${encodeURIComponent(svg)}`;
  iconSources.set(icon, source);
  return source;
}

export function WorkspacePathIcon({ path, size = 15 }: { path: string; size?: number }) {
  const name = path.slice(path.lastIndexOf("/") + 1).toLowerCase();
  const extension = name.includes(".") ? name.slice(name.lastIndexOf(".") + 1) : "";
  const icon = path.endsWith("/")
    ? defaultFolder
    : iconsByName.get(name) ?? iconsByExtension.get(extension) ?? defaultFile;
  return <img className="workspace-path-icon" src={iconSource(icon)} width={size} height={size} alt="" draggable={false} />;
}
