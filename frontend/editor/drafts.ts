export interface Draft {
  revision: string;
  base: string;
  content: string;
  updatedAt: string;
}

export function draftKey(workspace: string, path: string): string {
  return `knowledge-web:draft:${encodeURIComponent(workspace)}:${encodeURIComponent(path)}`;
}

export function readDraft(workspace: string, path: string, storage: Storage = localStorage): Draft | null {
  try {
    const value = JSON.parse(storage.getItem(draftKey(workspace, path)) ?? 'null') as Partial<Draft> | null;
    if (value && typeof value.revision === 'string' && typeof value.base === 'string'
      && typeof value.content === 'string' && typeof value.updatedAt === 'string') return value as Draft;
  } catch { /* 无法读取的草稿不覆盖文件。 */ }
  return null;
}

export function saveDraft(workspace: string, path: string, draft: Draft, storage: Storage = localStorage): boolean {
  try {
    storage.setItem(draftKey(workspace, path), JSON.stringify(draft));
    return true;
  } catch { return false; }
}

export function removeDraft(workspace: string, path: string, storage: Storage = localStorage): void {
  try { storage.removeItem(draftKey(workspace, path)); } catch { /* 写入文件成功不受浏览器存储限制影响。 */ }
}

export function relativePath(fromFile: string, target: string): string {
  const from = fromFile.split('/').slice(0, -1);
  const to = target.split('/');
  while (from.length && to.length && from[0] === to[0]) { from.shift(); to.shift(); }
  return `${'../'.repeat(from.length)}${to.join('/')}`;
}

export function rebaseExcerpt(markdown: string, destination: string): string {
  return markdown.replace(/\]\((<?)((?:library\/papers\/|annotations\/)[^\s)>]*)(>?)(?=[\s)])/g,
    (_match, opening: string, path: string, closing: string) => `](${opening}${relativePath(destination, path)}${closing}`);
}

export function appendExcerpt(content: string, excerpt: string): string {
  return `${content.replace(/\s*$/, '')}\n\n${excerpt.trim()}\n`;
}

export function initializeTemplate(template: string, title: string, paperId?: string, destination = 'notes/papers/note.md'): string {
  const today = new Date().toISOString().slice(0, 10);
  let content = template.replace(/^标题:.*$/m, `标题: ${JSON.stringify(title)}`)
    .replace(/^(创建日期|更新日期):.*$/gm, `$1: "${today}"`)
    .replace(/^# .+$/m, `# ${title}`);
  if (paperId) {
    content = content.replace(/^论文标识:.*$/m, `论文标识: ${JSON.stringify(paperId)}`)
      .replace(/复制后填写 `\.\.\/\.\.\/library\/papers\/<paper-id>\/paper\.(zh-CN|en)\.md`/g,
        (_match, language: string) => `[${language === 'en' ? '英文原文' : '中文译文'}](${relativePath(destination, `library/papers/${paperId}/paper.${language}.md`)})`);
  }
  return content;
}

export function changedLines(before: string, after: string): { before: string; after: string; line: number }[] {
  const left = before.split('\n');
  const right = after.split('\n');
  return Array.from({ length: Math.max(left.length, right.length) }, (_, index) => ({
    before: left[index] ?? '', after: right[index] ?? '', line: index + 1,
  })).filter(row => row.before !== row.after);
}
