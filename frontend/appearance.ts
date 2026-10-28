import { inject, readonly, ref, type InjectionKey } from 'vue';

export type PresetTheme = 'light' | 'dark' | 'warm';
export type ColorKey = 'background' | 'foreground' | 'accent';
export type FontSizeKey = 'readingFontSize' | 'editorFontSize';
export interface AppearanceSettings {
  theme: PresetTheme | 'custom';
  background: string;
  foreground: string;
  accent: string;
  readingFontSize: number;
  editorFontSize: number;
}

export const APPEARANCE_KEY = 'knowledge-appearance:v1';
export const presets: Record<PresetTheme, { name: string } & Pick<AppearanceSettings, ColorKey>> = {
  light: { name: '浅色', background: '#fffefa', foreground: '#303a33', accent: '#315b46' },
  dark: { name: '深色', background: '#1b211f', foreground: '#e4ebe6', accent: '#8abb9b' },
  warm: { name: '暖纸', background: '#f5ecd9', foreground: '#4b4034', accent: '#8b623f' },
};
export const fontLimits = {
  readingFontSize: { min: 12, max: 28, default: 17 },
  editorFontSize: { min: 12, max: 24, default: 13 },
} as const;
const validColor = (value: unknown): value is string => typeof value === 'string' && /^#[\da-f]{6}$/i.test(value);
function validSize(value: unknown, key: FontSizeKey): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= fontLimits[key].min && value <= fontLimits[key].max;
}
function defaults(): AppearanceSettings {
  const { name: _, ...colors } = presets.light;
  return { theme: 'light', ...colors, readingFontSize: 17, editorFontSize: 13 };
}
function parseSettings(raw: string | null): AppearanceSettings {
  const fallback = defaults();
  if (!raw) return fallback;
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== 'object' || Array.isArray(value)) return fallback;
  const saved = value as Record<string, unknown>;
  const theme = saved.theme === 'light' || saved.theme === 'dark' || saved.theme === 'warm' || saved.theme === 'custom' ? saved.theme : 'light';
  const colors = theme === 'custom' ? fallback : presets[theme];
  return {
    theme,
    background: theme === 'custom' && validColor(saved.background) ? saved.background.toLowerCase() : colors.background,
    foreground: theme === 'custom' && validColor(saved.foreground) ? saved.foreground.toLowerCase() : colors.foreground,
    accent: theme === 'custom' && validColor(saved.accent) ? saved.accent.toLowerCase() : colors.accent,
    readingFontSize: validSize(saved.readingFontSize, 'readingFontSize') ? saved.readingFontSize : fallback.readingFontSize,
    editorFontSize: validSize(saved.editorFontSize, 'editorFontSize') ? saved.editorFontSize : fallback.editorFontSize,
  };
}

type PreferenceStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
export function createAppearance(storage?: PreferenceStorage) {
  const storageError = ref('');
  const getStorage = (): PreferenceStorage => storage ?? window.localStorage;
  let initial: AppearanceSettings;
  try { initial = parseSettings(getStorage().getItem(APPEARANCE_KEY)); }
  catch { initial = defaults(); }
  const settings = ref(initial);
  function persist(): void {
    try { getStorage().setItem(APPEARANCE_KEY, JSON.stringify(settings.value)); storageError.value = ''; }
    catch { storageError.value = '浏览器无法保存外观设置，当前页面仍会应用，刷新后可能无法恢复。'; }
  }
  function setTheme(theme: PresetTheme): void {
    const { name: _, ...colors } = presets[theme];
    settings.value = { ...settings.value, ...colors, theme };
    persist();
  }
  function setColor(key: ColorKey, value: string): boolean {
    if (!validColor(value)) return false;
    settings.value = { ...settings.value, theme: 'custom', [key]: value.toLowerCase() };
    persist();
    return true;
  }
  function setFontSize(key: FontSizeKey, value: number): void {
    if (!validSize(value, key)) return;
    settings.value = { ...settings.value, [key]: value };
    persist();
  }
  function reset(): void {
    settings.value = defaults();
    try { getStorage().removeItem(APPEARANCE_KEY); storageError.value = ''; }
    catch { storageError.value = '浏览器无法保存外观设置，当前页面已恢复默认，刷新后可能无法恢复。'; }
  }
  return { settings: readonly(settings), storageError: readonly(storageError), setTheme, setColor, setFontSize, reset };
}
export type Appearance = ReturnType<typeof createAppearance>;
export const appearanceKey: InjectionKey<Appearance> = Symbol('appearance');
export function useAppearance(): Appearance { return inject(appearanceKey, null) ?? createAppearance(); }

function luminance(color: string): number {
  const channels = [1, 3, 5].map(start => {
    const channel = Number.parseInt(color.slice(start, start + 2), 16) / 255;
    return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return channels[0]! * 0.2126 + channels[1]! * 0.7152 + channels[2]! * 0.0722;
}
export function getColorScheme(color: string): 'light' | 'dark' { return luminance(color) < 0.179 ? 'dark' : 'light'; }
export function applyAppearance(settings: Readonly<AppearanceSettings>, root: HTMLElement = document.documentElement): void {
  const dark = getColorScheme(settings.background) === 'dark';
  root.dataset.theme = settings.theme;
  root.dataset.colorScheme = dark ? 'dark' : 'light';
  root.style.colorScheme = dark ? 'dark' : 'light';
  for (const [key, value] of Object.entries({
    '--surface': settings.background,
    '--ink': settings.foreground,
    '--accent': settings.accent,
    '--on-accent': luminance(settings.accent) > 0.179 ? '#111111' : '#ffffff',
    '--reading-font-size': `${settings.readingFontSize}px`,
    '--editor-font-size': `${settings.editorFontSize}px`,
  })) root.style.setProperty(key, value);
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', settings.background);
}
