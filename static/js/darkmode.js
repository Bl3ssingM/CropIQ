(function () {
  const userPref = localStorage.getItem('darkmode');
  const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;

  const shouldEnableDark = userPref === 'enabled' || (!userPref && prefersDark);

  if (shouldEnableDark) {
    document.body.classList.add('dark');
  }
})();

document.addEventListener('DOMContentLoaded', () => {
  const mainToggle = document.getElementById('darkmode-toggle');
  const sidebarToggle = document.getElementById('darkmode-toggle-sidebar');
  const body = document.body;

  const isDark = body.classList.contains('dark');
  if (mainToggle) mainToggle.checked = isDark;
  if (sidebarToggle) sidebarToggle.checked = isDark;

  function setDarkMode(enabled) {
    if (enabled) {
      body.classList.add('dark');
      localStorage.setItem('darkmode', 'enabled');
    } else {
      body.classList.remove('dark');
      localStorage.setItem('darkmode', 'disabled');
    }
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
