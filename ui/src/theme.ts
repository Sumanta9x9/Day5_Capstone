import { createDarkTheme, createLightTheme, tokens, type BrandVariants, type Theme } from '@fluentui/react-components';

/** Dynamics-style blue ramp anchored on #0F6CBD (80) and #0078D4-family highlights. */
export const brand: BrandVariants = {
  10: '#061724', 20: '#082338', 30: '#0A2E4A', 40: '#0C3B5E', 50: '#0E4775', 60: '#0F548C', 70: '#115EA3', 80: '#0F6CBD',
  90: '#2886DE', 100: '#479EF5', 110: '#62ABF5', 120: '#77B7F7', 130: '#96C6FA', 140: '#B4D6FA', 150: '#CFE4FA', 160: '#EBF3FC',
};
const font = `'Segoe UI Variable Text','Segoe UI Variable','Segoe UI',system-ui,-apple-system,'Helvetica Neue',Arial,sans-serif`;
const base = { fontFamilyBase: font };

export const lightTheme: Theme = {
  ...createLightTheme(brand), ...base,
  colorNeutralBackground2: '#F3F4F6', colorNeutralBackground3: '#EEF0F3',
};
export const darkTheme: Theme = { ...createDarkTheme(brand), ...base, colorBrandForeground1: brand[110], colorBrandForeground2: brand[120] };

/** The app bar stays deep blue in both themes (Dynamics model-driven chrome). */
export const appBarVars = { '--hgr-appbar': brand[30], '--hgr-appbar-fg': '#FFFFFF', '--hgr-appbar-fg-dim': brand[150] } as React.CSSProperties;

/** Entity type -> palette token (resolved to hex for canvas rendering). */
export const ENTITY_TOKENS: Record<string, string> = {
  Drug: tokens.colorPaletteBlueBorderActive,
  Condition: tokens.colorPaletteRedBorderActive,
  Lab: tokens.colorPaletteTealBorderActive,
  Procedure: tokens.colorPaletteGreenBorderActive,
  Policy: tokens.colorPalettePurpleBorderActive,
  Guideline: tokens.colorPaletteMarigoldBorderActive,
  DrugClass: tokens.colorPaletteSteelBorderActive,
  Finding: tokens.colorPaletteDarkOrangeBorderActive,
  // types emitted by the real backend's entity resolver
  Enzyme: tokens.colorPaletteCranberryBorderActive,
  SOP: tokens.colorPaletteBerryBorderActive,
  Regulation: tokens.colorPaletteLightTealBorderActive,
};
export const ENTITY_TYPES = Object.keys(ENTITY_TOKENS);

/** Resolve `var(--x)` token strings to a computed colour for canvas/WebGL. */
export function resolveToken(tokenVar: string, el: Element = document.querySelector('.fui-FluentProvider') ?? document.body): string {
  const m = /var\((--[^),\s]+)/.exec(tokenVar);
  if (!m) return tokenVar;
  return getComputedStyle(el).getPropertyValue(m[1]).trim() || '#888';
}
