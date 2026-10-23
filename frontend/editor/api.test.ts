import { afterEach, expect, it, vi } from 'vitest';
import { ApiError, request } from '../api';

afterEach(() => vi.unstubAllGlobals());

it('以同源会话和调用方版本条件保存内容', async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ revision: 'next' })));
  vi.stubGlobal('fetch', fetchMock);
  await expect(request('/api/documents', { method: 'PUT', headers: { 'If-Match': '"previous"' }, body: JSON.stringify({ content: '# 笔记' }) })).resolves.toEqual({ revision: 'next' });
  const options = fetchMock.mock.calls[0]![1] as RequestInit;
  expect(options.credentials).toBe('same-origin');
  expect(new Headers(options.headers).get('If-Match')).toBe('"previous"');
  expect(new Headers(options.headers).get('Content-Type')).toBe('application/json');
});

it('401 提示登录并保留具体错误，412 作为可判定冲突返回', async () => {
  const onAuth = vi.fn();
  window.addEventListener('knowledge-auth-required', onAuth);
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ detail: '请登录' }), { status: 401 })).mockResolvedValueOnce(new Response(JSON.stringify({ detail: '文件已变化' }), { status: 412 })));
  await expect(request('/api/workspace')).rejects.toMatchObject({ status: 401, detail: '请登录' });
  expect(onAuth).toHaveBeenCalledTimes(1);
  await expect(request('/api/documents')).rejects.toBeInstanceOf(ApiError);
  expect(onAuth).toHaveBeenCalledTimes(1);
  window.removeEventListener('knowledge-auth-required', onAuth);
});

it('接受没有响应正文的成功删除', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 204 })));
  await expect(request('/api/annotations/id', { method: 'DELETE' })).resolves.toBeUndefined();
});
