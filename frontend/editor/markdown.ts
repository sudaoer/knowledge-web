import MarkdownIt from 'markdown-it';
import DOMPurify from 'dompurify';
import katex from 'katex';

export interface Heading { id: string; level: number; title: string }
export interface RenderedDocument { html: string; headings: Heading[] }
interface RenderContext { path: string; headings: Heading[]; used: Map<string, number> }

const markdown = new MarkdownIt({ html: true, linkify: true, typographer: false });

const sanitizeSourceHtml = (html: string): string => DOMPurify.sanitize(html, {
  USE_PROFILES: { html: true },
  FORBID_TAGS: ['style', 'iframe', 'form', 'input', 'button', 'textarea'],
  FORBID_ATTR: ['style'],
});
markdown.renderer.rules.html_block = (tokens, index) => sanitizeSourceHtml(tokens[index]!.content);
markdown.renderer.rules.html_inline = (tokens, index) => tokens[index]!.content.replace(/\s+style\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, '');

markdown.inline.ruler.before('escape', 'inline_math', (state, silent) => {
  if (state.src[state.pos] !== '$' || state.src[state.pos + 1] === '$') return false;
  const start = state.pos + 1;
  if (/\s/.test(state.src[start] ?? '')) return false;
  let end = start;
  while ((end = state.src.indexOf('$', end)) !== -1) {
    if (state.src[end - 1] !== '\\') break;
    end++;
  }
  if (end < 0 || /\s/.test(state.src[end - 1] ?? '') || state.src.slice(start, end).includes('\n')) return false;
  if (!silent) {
    const token = state.push('math_inline', 'span', 0);
    token.content = state.src.slice(start, end);
  }
  state.pos = end + 1;
  return true;
});

markdown.block.ruler.before('fence', 'display_math', (state, startLine, endLine, silent) => {
  const first = state.src.slice(state.bMarks[startLine]! + state.tShift[startLine]!, state.eMarks[startLine]);
  if (!first.startsWith('$$')) return false;
  let content = first.slice(2);
  let end = startLine;
  if (content.trimEnd().endsWith('$$')) content = content.trimEnd().slice(0, -2);
  else {
    const chunks = [content];
    let closed = false;
    for (end = startLine + 1; end < endLine; end++) {
      const line = state.src.slice(state.bMarks[end]! + state.tShift[end]!, state.eMarks[end]);
      if (line.trimEnd().endsWith('$$')) {
        chunks.push(line.trimEnd().slice(0, -2));
        closed = true;
        break;
      }
      chunks.push(line);
    }
    if (!closed) return false;
    content = chunks.join('\n');
  }
  if (silent) return true;
  const token = state.push('math_block', 'div', 0);
  token.block = true;
  token.content = content.trim();
  token.map = [startLine, end + 1];
  state.line = end + 1;
  return true;
});

markdown.renderer.rules.math_inline = (tokens, index) => katex.renderToString(tokens[index]!.content, { throwOnError: false });
markdown.renderer.rules.math_block = (tokens, index) => `<div class="math-display">${katex.renderToString(tokens[index]!.content, { displayMode: true, throwOnError: false })}</div>`;

markdown.renderer.rules.heading_open = (tokens, index, options, environment: RenderContext, self) => {
  const inline = tokens[index + 1];
  const title = (inline?.children ?? []).map(token => token.type === 'html_inline' ? '' : token.content).join('') || inline?.content || '';
  const stem = title.toLowerCase().replace(/[^\p{L}\p{N}\s_-]/gu, '').trim().replace(/\s+/g, '-') || 'section';
  const count = environment.used.get(stem) ?? 0;
  environment.used.set(stem, count + 1);
  const id = count ? `${stem}-${count}` : stem;
  tokens[index]!.attrSet('id', id);
  environment.headings.push({ id, title, level: Number(tokens[index]!.tag.slice(1)) });
  return self.renderToken(tokens, index, options);
};

const defaultImage = markdown.renderer.rules.image!;
markdown.renderer.rules.image = (tokens, index, options, environment: RenderContext, self) => {
  const token = tokens[index]!;
  const src = token.attrGet('src') ?? '';
  if (src && !/^(?:https?:|data:|blob:)/i.test(src)) {
    token.attrSet('src', `/api/resources?from=${encodeURIComponent(environment.path)}&path=${encodeURIComponent(src)}`);
  }
  token.attrSet('loading', 'lazy');
  return defaultImage(tokens, index, options, environment, self);
};

export function withoutFrontmatter(content: string): string {
  return content.replace(/^\uFEFF?---\r?\n[\s\S]*?\r?\n(?:---|\.\.\.)(?:\r?\n|$)/, '');
}

export function renderDocument(content: string, path: string): RenderedDocument {
  const environment: RenderContext = { path, headings: [], used: new Map() };
  const html = DOMPurify.sanitize(markdown.render(withoutFrontmatter(content), environment), {
    USE_PROFILES: { html: true, mathMl: true, svg: true },
    ADD_ATTR: ['target'],
    FORBID_TAGS: ['style', 'iframe', 'form', 'input', 'button', 'textarea'],
  });
  const container = document.createElement('div');
  container.innerHTML = html;
  for (const image of container.querySelectorAll('img')) {
    const src = image.getAttribute('src') ?? '';
    if (src && !/^(?:https?:|data:|blob:|\/api\/resources\?)/i.test(src)) {
      image.setAttribute('src', `/api/resources?from=${encodeURIComponent(path)}&path=${encodeURIComponent(src)}`);
    }
  }
  for (const link of container.querySelectorAll('a[target="_blank"]')) link.setAttribute('rel', 'noopener noreferrer');
  return { html: container.innerHTML, headings: environment.headings };
}
