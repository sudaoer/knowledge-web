import { describe, expect, it } from 'vitest';
import { APPEARANCE_KEY, applyAppearance, createAppearance, getColorScheme, presets } from './appearance';

function memoryStorage(initial: Record<string, string> = {}) {
  const entries = new Map(Object.entries(initial));
  return {
    entries,
    getItem: (key: string) => entries.get(key) ?? null,
    setItem: (key: string, value: string) => { entries.set(key, value); },
    removeItem: (key: string) => { entries.delete(key); },
  };
}

describe('外观偏好', () => {
  it('首次打开使用默认配色和独立字号，不写入浏览器存储', () => {
    const storage = memoryStorage();
    expect(createAppearance(storage).settings.value).toEqual({
      theme: 'light', background: '#fffefa', foreground: '#303a33', accent: '#315b46', readingFontSize: 17, editorFontSize: 13,
    });
    expect(storage.entries.size).toBe(0);
  });

  it('保存自定义三色与独立字号，重新打开后恢复；选择预设保留字号', () => {
    const storage = memoryStorage();
    const appearance = createAppearance(storage);
    appearance.setTheme('dark');
    appearance.setFontSize('readingFontSize', 28);
    appearance.setFontSize('editorFontSize', 24);
    appearance.setColor('background', '#121212');
    appearance.setColor('foreground', '#FEDCBA');
    appearance.setColor('accent', '#BADA55');
    const reopened = createAppearance(storage);
    expect(reopened.settings.value).toEqual({ theme: 'custom', background: '#121212', foreground: '#fedcba', accent: '#bada55', readingFontSize: 28, editorFontSize: 24 });
    reopened.setTheme('warm');
    expect(reopened.settings.value).toMatchObject({ theme: 'warm', background: presets.warm.background, readingFontSize: 28, editorFontSize: 24 });
    expect(appearance.settings.value.theme).toBe('custom');
  });

  it('恢复默认保留所有草稿与阅读位置', () => {
    const remaining = {
      'knowledge-draft:workspace:note.md': '草稿',
      'knowledge-reading:source': JSON.stringify({ fontSize: 23, block: 'b0001' }),
      'knowledge-annotation-draft:paper': '批注草稿',
    };
    const storage = memoryStorage(remaining);
    const appearance = createAppearance(storage);
    appearance.setTheme('dark');
    appearance.reset();
    expect(Object.fromEntries(storage.entries)).toEqual(remaining);
    expect(createAppearance(storage).settings.value).toEqual(appearance.settings.value);
  });

  it.each(['{broken', 'null', '[]', '7'])('损坏或非对象设置 %s 使用默认值', raw => {
    const appearance = createAppearance(memoryStorage({ [APPEARANCE_KEY]: raw }));
    expect(appearance.settings.value.theme).toBe('light');
    expect(appearance.settings.value.readingFontSize).toBe(17);
  });

  it('按字段恢复有效值，拒绝非法颜色、非整数和越界字号', () => {
    const storage = memoryStorage({ [APPEARANCE_KEY]: JSON.stringify({ theme: 'custom', background: 'red; display:none', foreground: '#E4EBE6', accent: '#xyzxyz', readingFontSize: 40, editorFontSize: 18 }) });
    const appearance = createAppearance(storage);
    expect(appearance.settings.value).toMatchObject({ background: '#fffefa', foreground: '#e4ebe6', accent: '#315b46', readingFontSize: 17, editorFontSize: 18 });
    const before = { ...appearance.settings.value };
    expect(appearance.setColor('background', '#abc')).toBe(false);
    appearance.setFontSize('readingFontSize', 11);
    appearance.setFontSize('readingFontSize', 29);
    appearance.setFontSize('editorFontSize', 24.5);
    appearance.setFontSize('editorFontSize', Number.NaN);
    expect(appearance.settings.value).toEqual(before);
  });

  it('存储读写失败时仍可调整和重置，恢复写入后清除提示', () => {
    const stored = memoryStorage();
    let blocked = true;
    const storage = {
      getItem: (_key: string): string | null => { throw new DOMException('禁止读取', 'SecurityError'); },
      setItem: (key: string, value: string) => { if (blocked) throw new DOMException('空间不足', 'QuotaExceededError'); stored.setItem(key, value); },
      removeItem: (_key: string) => { throw new DOMException('禁止写入', 'SecurityError'); },
    };
    const appearance = createAppearance(storage);
    appearance.setTheme('dark');
    expect(appearance.settings.value.theme).toBe('dark');
    expect(appearance.storageError.value).toContain('无法保存');
    appearance.reset();
    expect(appearance.settings.value.theme).toBe('light');
    expect(appearance.storageError.value).toContain('已恢复默认');
    blocked = false;
    appearance.setFontSize('editorFontSize', 19);
    expect(appearance.storageError.value).toBe('');
    expect(createAppearance(stored).settings.value.editorFontSize).toBe(19);
  });

  it('应用实际颜色与字号，并根据自定义背景决定明暗模式', () => {
    const appearance = createAppearance(memoryStorage());
    const root = document.createElement('div');
    appearance.setColor('background', '#101820');
    appearance.setColor('foreground', '#fafafa');
    appearance.setColor('accent', '#ccbbaa');
    appearance.setFontSize('readingFontSize', 22);
    applyAppearance(appearance.settings.value, root);
    expect(root.dataset.colorScheme).toBe('dark');
    expect(root.style.getPropertyValue('--surface')).toBe('#101820');
    expect(root.style.getPropertyValue('--ink')).toBe('#fafafa');
    expect(root.style.getPropertyValue('--accent')).toBe('#ccbbaa');
    expect(root.style.getPropertyValue('--reading-font-size')).toBe('22px');
    expect(root.style.getPropertyValue('--editor-font-size')).toBe('13px');
    expect(root.style.getPropertyValue('--on-accent')).toBe('#111111');
    expect(getColorScheme('#ffffff')).toBe('light');
  });
});
