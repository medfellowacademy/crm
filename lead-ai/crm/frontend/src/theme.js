import { useEffect } from 'react';

// The look of the CRM: orange and white, with soft raised ("clay") buttons and number boxes, and flat
// tables and forms. antd's own settings are here; everything else is in clay.css, under `body.clay`.
export const FONT = "Rubik, 'Segoe UI', -apple-system, sans-serif";

export const antdTheme = {
  token: {
    colorPrimary: '#d95f00',
    colorInfo: '#d95f00',
    colorLink: '#b84a00',
    colorLinkHover: '#d95f00',
    colorSuccess: '#2f8a55',
    colorWarning: '#e08a00',
    colorError: '#c62f14',
    // The named colours used by tags and badges, kept to warm shades.
    blue: '#e06a10',
    geekblue: '#a8623a',
    purple: '#8a4b2a',
    cyan: '#4d7c5a',
    colorTextBase: '#271a13',
    colorTextSecondary: '#5b4a40',
    colorTextTertiary: '#75655c',
    colorTextDescription: '#75655c',
    colorTextPlaceholder: '#8c7d74',
    colorBorder: '#ddd3cd',
    colorBorderSecondary: '#eee8e4',
    borderRadius: 12,
    borderRadiusLG: 18,
    borderRadiusSM: 9,
    controlHeight: 36,
    fontFamily: FONT,
  },
  components: {
    Button: { colorPrimary: '#ff8527', colorPrimaryHover: '#ff974a', colorPrimaryActive: '#f27512', primaryColor: '#2b1303', primaryShadow: 'none', fontWeight: 500 },
    Table: { headerBg: '#faf7f5', headerColor: '#5b4a40', headerSplitColor: 'transparent', rowHoverBg: '#fff6ee', borderColor: '#eee8e4' },
    Modal: { borderRadiusLG: 26, titleFontSize: 19 },
    Tabs: { titleFontSize: 14.5, itemSelectedColor: '#2b1303', itemColor: '#5b4a40', itemHoverColor: '#b84a00' },
    Segmented: { trackBg: '#f1ebe7', itemSelectedBg: '#ffd9ba', itemSelectedColor: '#2b1303' },
  },
};

// The office TV has its own design, so the look is switched on by the screens that use it.
export function useClay() {
  useEffect(() => {
    document.body.classList.add('clay');
    return () => document.body.classList.remove('clay');
  }, []);
}
