#!/usr/bin/env node
/**
 * 从本地 lucide-react 包抽取导航/操作图标，转换为无 React 依赖的纯 SVG。
 *
 * 用法：
 *   node scripts/extract_lucide_icons.mjs [lucide-icons-dir]
 *
 * 默认 lucide 目录指向 cheeses 参考仓库的 node_modules；图标源为 ISC 许可的
 * lucide（https://lucide.dev）。生成结果落在 src/ui/assets/icons/。
 * 只抽取本项目用到的图标，业务代码直接以 SVG 文件为唯一素材来源。
 */
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const OUT_DIR = join(ROOT, 'src/ui/assets/icons');

// Clipora 导航/动作 → lucide 图标名（kebab-case）。
const ICONS = {
  history: 'clipboard-list',
  favorites: 'star',
  capture: 'crop',
  record: 'video',
  videos: 'film',
  assistant: 'sparkles',
  organization: 'layers',
  translate: 'languages',
  data: 'database',
  settings: 'settings',
  cat_link: 'link',
  cat_code: 'code',
  cat_todo: 'square-check',
  cat_account: 'at-sign',
  cat_prompt: 'file-text',
  cat_image: 'image',
  cat_text: 'file-text',
};

const FALLBACK =
  '/Users/magic/xqy/cheeseh-v1/cheeses/apps/web/node_modules/lucide-react/dist/esm/icons';
const ICONS_DIR = process.argv[2] || FALLBACK;

/** 从 .mjs 源码中定位 `node: [ ... ]` 字面量并返回其中的元素数组。 */
function extractNode(source) {
  const marker = 'node: [';
  const start = source.indexOf(marker);
  if (start < 0) throw new Error('未找到 icon node 数组');
  const open = source.indexOf('[', start);
  let depth = 0;
  let inStr = null;
  let esc = false;
  for (let i = open; i < source.length; i++) {
    const ch = source[i];
    if (inStr) {
      if (esc) esc = false;
      else if (ch === '\\') esc = true;
      else if (ch === inStr) inStr = null;
      continue;
    }
    if (ch === '"' || ch === "'") inStr = ch;
    else if (ch === '[') depth++;
    else if (ch === ']') {
      depth--;
      if (depth === 0) return eval(source.slice(open, i + 1)); // eslint-disable-line no-eval
    }
  }
  throw new Error('node 数组未闭合');
}

function attrs(element, key) {
  const skip = new Set(['key']);
  return Object.entries(element)
    .filter(([k, v]) => !skip.has(k) && v !== undefined)
    .map(([k, v]) => `${k}="${String(v)}"`)
    .join(' ');
}

function renderElement([tag, attrs_], indent) {
  const body = attrs(attrs_);
  return `${indent}<${tag} ${body}/>`;
}

function toSvg(node) {
  const inner = node.map((el) => renderElement(el, '    ')).join('\n');
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">\n${inner}\n</svg>\n`;
}

mkdirSync(OUT_DIR, { recursive: true });
for (const [name, lucide] of Object.entries(ICONS)) {
  const file = join(ICONS_DIR, `${lucide}.mjs`);
  const source = readFileSync(file, 'utf8');
  const node = extractNode(source);
  writeFileSync(join(OUT_DIR, `${name}.svg`), toSvg(node));
  console.log(`✓ ${name}.svg ← ${lucide}`);
}
