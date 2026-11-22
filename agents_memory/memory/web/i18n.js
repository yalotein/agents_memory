// EN/ZH dictionaries for the Workbench. Touches the DOM only when a function is called.
const COOKIE = /(?:^|;\s*)am_ui_language=(en|zh)(?:;|$)/;
let language = 'en';
let messages = {};

function fromTag(value) {
  const tag = String(value || '').toLowerCase();
  return tag.startsWith('zh') ? 'zh' : tag.startsWith('en') ? 'en' : null;
}

export function resolveLanguage({ cookie = '', lng = null, navigatorLanguage = null } = {}) {
  const match = COOKIE.exec(cookie || '');
  return (match && match[1]) || fromTag(lng) || fromTag(navigatorLanguage) || 'en';
}

export function currentLanguage() {
  return language;
}

async function load(lang) {
  language = lang;
  try {
    const response = await fetch(`/workbench/locales/${lang}.json`);
    messages = response.ok ? await response.json() : {};
  } catch {
    messages = {};
  }
}

function resolveHere() {
  return resolveLanguage({
    cookie: document.cookie,
    lng: localStorage.getItem('lng'),
    navigatorLanguage: navigator.language,
  });
}

async function switchTo(next) {
  await load(next);
  applyI18n();
  document.dispatchEvent(new CustomEvent('am:languagechange', { detail: { language: next } }));
}

export async function initI18n() {
  await load(resolveHere());
  applyI18n();
  // Another tab (Workbench or RAGFlow) changed `lng`: follow it without a reload.
  window.addEventListener('storage', (event) => {
    if (event.key !== 'lng') return;
    const next = resolveHere();
    if (next !== language) switchTo(next);
  });
}

// The account's saved language applies only when this browser holds no choice of its own (design 40 section 2.1).
export async function adoptSavedLanguage(saved) {
  if (saved !== 'en' && saved !== 'zh') return;
  if (COOKIE.test(document.cookie || '') || localStorage.getItem('lng')) return;
  if (saved !== language) await switchTo(saved);
}

// A count `n` picks the `<key>_one` form where the language has one (MUI-14); Chinese has no plural.
export function t(key, params = {}) {
  const one = typeof params.n === 'number' && new Intl.PluralRules(language).select(params.n) === 'one';
  const text = (one && messages[`${key}_one`]) || messages[key];
  if (typeof text !== 'string') return key;
  return text.replace(/\{(\w+)\}/g, (whole, name) => (name in params ? String(params[name]) : whole));
}

export function applyI18n(root = document) {
  for (const node of root.querySelectorAll('[data-i18n]')) node.textContent = t(node.dataset.i18n);
  for (const node of root.querySelectorAll('[data-i18n-placeholder]')) {
    node.setAttribute('placeholder', t(node.dataset.i18nPlaceholder));
  }
  for (const node of root.querySelectorAll('[data-i18n-aria-label]')) {
    node.setAttribute('aria-label', t(node.dataset.i18nAriaLabel));
  }
  for (const node of root.querySelectorAll('[data-i18n-title]')) node.setAttribute('title', t(node.dataset.i18nTitle));
  document.documentElement.lang = language === 'zh' ? 'zh-CN' : 'en';
}

export async function setLanguage(lang) {
  const next = lang === 'zh' ? 'zh' : 'en';
  // The gateway sets the am_ui_language cookie; without a gateway the call fails and is ignored.
  await fetch('/workbench/language', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', 'X-AM-Workbench': '1' },
    body: JSON.stringify({ language: next }),
  }).catch(() => null);
  // Written after the cookie, so other tabs re-resolving on this storage event read the new cookie.
  localStorage.setItem('lng', next === 'zh' ? 'zh-Hans' : 'en');
  await switchTo(next);
}

// Dates in the interface language, 24-hour, as design 31 rule 14 shows them ("21 Nov 2026, 15:02").
export function formatDate(iso, { time = true } = {}) {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso);
  const options = { day: 'numeric', month: 'short', year: 'numeric', ...(time ? { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' } : {}) };
  return new Intl.DateTimeFormat(language === 'zh' ? 'zh-CN' : 'en-GB', options).format(date);
}

export function errorText(error) {
  if (!error || !error.code) return t('error.unavailable');
  return (language === 'zh' && error.messageZh) || error.message || t('error.unavailable');
}
