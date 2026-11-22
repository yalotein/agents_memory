// Classic blocking script in <head>: drop the dark class before first paint when the stored or system
// theme is light, so a light page never flashes dark (design 31 section 5). theme.js keeps it current.
(() => {
  const value = localStorage.getItem('ragflow-ui-theme');
  const light = value === 'light' || (value !== 'dark' && matchMedia('(prefers-color-scheme: light)').matches);
  if (light) document.documentElement.classList.remove('dark');
})();
