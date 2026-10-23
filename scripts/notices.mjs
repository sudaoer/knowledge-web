// 汇总实际安装的生产依赖许可，随浏览器产物一起保留。
import { existsSync, readFileSync, realpathSync, readdirSync, mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';

const root = resolve(import.meta.dirname, '..');
const seen = new Map();
function locate(name, from) {
  for (let directory = from; ; directory = dirname(directory)) {
    const candidate = join(directory, 'node_modules', name, 'package.json');
    if (existsSync(candidate)) return realpathSync(candidate);
    if (directory === dirname(directory)) throw new Error(`未找到已安装依赖：${name}`);
  }
}
function collect(name, from) {
  const path = locate(name, from);
  const directory = dirname(path);
  const pkg = JSON.parse(readFileSync(path, 'utf8'));
  const key = `${pkg.name}@${pkg.version}`;
  if (seen.has(key)) return;
  const licenses = readdirSync(directory).filter(file => /^(licen[cs]e|copying|notice)(?:[._-]|$)/i.test(file));
  if (!licenses.length) throw new Error(`依赖缺少根目录许可文件：${key}`);
  seen.set(key, licenses.map(file => `${file}\n${readFileSync(join(directory, file), 'utf8')}`).join('\n\n'));
  for (const child of Object.keys(pkg.dependencies || {})) collect(child, directory);
}
const pkg = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8'));
for (const name of Object.keys(pkg.dependencies)) collect(name, root);
mkdirSync(join(root, 'knowledge_web/licenses'), { recursive: true });
const text = '浏览器依赖许可\n\n由 scripts/notices.mjs 从已安装的锁定依赖生成。\n\n' +
  [...seen].sort(([a], [b]) => a.localeCompare(b)).map(([name, license]) => `${name}\n${'='.repeat(name.length)}\n${license}`).join('\n\n');
writeFileSync(join(root, 'knowledge_web/licenses/third-party.txt'), text.split('\n').map(line => line.trimEnd()).join('\n').trimEnd() + '\n');
