// Shows the guide in the current language. Loaded as a module so the page needs no inline script under the CSP.
import { currentLanguage, initI18n } from './i18n.js';
import { initTheme } from './theme.js';

initTheme();
await initI18n(); // also sets <html lang>
const language = currentLanguage();
for (const guide of document.querySelectorAll('[data-guide]')) guide.hidden = guide.dataset.guide !== language;
document.title = document.getElementById(`guide-${language}`).dataset.title;
