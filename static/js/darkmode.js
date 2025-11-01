(function () {
  const userPref = localStorage.getItem('darkmode');
  const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
  const shouldEnableDark = userPref === 'enabled' || (!userPref && prefersDark);
  
  // Ensure dark mode is applied to both html and body
  document.documentElement.classList.toggle('dark', shouldEnableDark);
  document.body.classList.toggle('dark', shouldEnableDark);
  
  // Listen for system dark mode changes
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', e => {
    if (localStorage.getItem('darkmode') === null) {
      document.documentElement.classList.toggle('dark', e.matches);
      document.body.classList.toggle('dark', e.matches);
    }
  });
})();

document.addEventListener('DOMContentLoaded', () => {
  const mainToggle = document.getElementById('darkmode-toggle');
  const sidebarToggle = document.getElementById('darkmode-toggle-sidebar');
  const body = document.body;

  const isDark = body.classList.contains('dark');
  if (mainToggle) mainToggle.checked = isDark;
  if (sidebarToggle) sidebarToggle.checked = isDark;

  function setDarkMode(enabled) {
    document.documentElement.classList.toggle('dark', enabled);
    body.classList.toggle('dark', enabled);
    localStorage.setItem('darkmode', enabled ? 'enabled' : 'disabled');
    if (mainToggle) mainToggle.checked = enabled;
    if (sidebarToggle) sidebarToggle.checked = enabled;
  }

  if (mainToggle) {
    mainToggle.addEventListener('change', () => {
      setDarkMode(mainToggle.checked);
    });
  }

  if (sidebarToggle) {
    sidebarToggle.addEventListener('change', () => {
      setDarkMode(sidebarToggle.checked);
    });
  }
});
