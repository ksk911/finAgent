/**
 * Arth — Shared UI Components
 * Injects consistent header and footer across all pages.
 * 
 * Usage: <script src="/static/common-ui.js"></script>
 * 
 * Options (set before script loads or via data attributes on script tag):
 *   data-header="false"  — skip header injection
 *   data-footer="false"  — skip footer injection
 *   data-active="about"  — highlight active nav item
 */

// --- Google Analytics (gtag.js) ---
(function() {
  var GA_ID = 'G-5WV0Y1KEZZ';
  if (!window.__ga_loaded) {
    var s = document.createElement('script');
    s.async = true;
    s.src = 'https://www.googletagmanager.com/gtag/js?id=' + GA_ID;
    document.head.appendChild(s);
    window.dataLayer = window.dataLayer || [];
    window.gtag = function(){ dataLayer.push(arguments); };
    gtag('js', new Date());
    gtag('config', GA_ID);
    window.__ga_loaded = true;
  }
})();

(function () {
  const script = document.currentScript;
  const headerMode = script?.getAttribute('data-header') || 'default'; // 'default' | 'false' | 'scroll-reveal'
  const skipHeader = headerMode === 'false';
  const scrollReveal = headerMode === 'scroll-reveal';
  const skipFooter = script?.getAttribute('data-footer') === 'false';
  const hideCta = script?.getAttribute('data-hide-cta') === 'true';
  const activePage = script?.getAttribute('data-active') || '';

  const navLinks = [
    { href: '/', label: 'Home', id: 'home' },
    { href: '/about', label: 'About', id: 'about' },
    { href: '/blogs', label: 'Blog', id: 'blog' },
    { href: '/scenarios', label: 'Scenarios', id: 'scenarios' },
    { href: '/careers', label: 'Careers', id: 'careers' },
  ];

  function navHTML() {
    return navLinks.map(link => {
      const isActive = activePage === link.id;
      const cls = isActive
        ? 'text-sm font-medium text-gray-900'
        : 'text-sm font-medium text-gray-500 hover:text-gray-900 transition-colors';
      return `<a href="${link.href}" class="${cls}">${link.label}</a>`;
    }).join('');
  }

  // --- HEADER ---
  function injectHeader() {
    if (skipHeader) return;
    // Don't inject if page already has a <header> tag
    if (document.querySelector('header[data-shared]')) return;

    const header = document.createElement('header');
    header.setAttribute('data-shared', 'true');

    // Apply hidden state immediately for scroll-reveal to prevent flash
    if (scrollReveal) {
      header.className = 'bg-white/95 backdrop-blur-sm border-b border-gray-100 px-4 sm:px-6 py-3 flex items-center justify-between fixed top-0 left-0 right-0 z-50';
      header.style.transform = 'translateY(-100%)';
      header.style.opacity = '0';
      header.style.transition = 'transform 0.3s ease, opacity 0.3s ease';
    } else {
      header.className = 'bg-white/95 backdrop-blur-sm border-b border-gray-100 px-4 sm:px-6 py-3 flex items-center justify-between sticky top-0 z-50';
    }
    header.innerHTML = `
      <a href="/" class="flex items-center gap-2 sm:gap-3 no-underline shrink-0">
        <img src="/static/img/logo.png" alt="Arth" class="h-8 sm:h-9 rounded-lg">
        <div>
          <span class="text-base sm:text-lg font-bold text-gray-800 leading-tight">Arth</span>
          <p class="hidden sm:block text-[10px] text-gray-400 -mt-0.5 font-medium">Your Wealth Companion</p>
        </div>
      </a>
      <nav class="flex items-center gap-4 sm:gap-6">
        ${navHTML()}
        ${hideCta ? '' : '<a id="shared-nav-cta" href="/app" class="text-sm font-medium text-white bg-gray-900 px-4 py-2 rounded-lg hover:bg-gray-800 transition-colors hidden sm:inline-block">Try Arth</a>'}
      </nav>
    `;

    document.body.prepend(header);

    // Scroll-reveal: show header after scrolling past hero
    if (scrollReveal) {
      let revealed = false;
      const revealThreshold = window.innerHeight * 0.6; // 60% of viewport

      function checkScroll() {
        const scrolled = window.scrollY > revealThreshold;
        if (scrolled && !revealed) {
          header.style.transform = 'translateY(0)';
          header.style.opacity = '1';
          revealed = true;
        } else if (!scrolled && revealed) {
          header.style.transform = 'translateY(-100%)';
          header.style.opacity = '0';
          revealed = false;
        }
      }

      window.addEventListener('scroll', checkScroll, { passive: true });
      checkScroll();
    }
    // Check auth state and update CTA
    fetch('/auth/me').then(r => {
      if (r.ok) return r.json();
      return null;
    }).then(data => {
      const cta = document.getElementById('shared-nav-cta');
      if (data && data.status === 'ok') {
        // User is logged in — show avatar + sign out instead of CTA
        if (cta) cta.remove();
        const nav = header.querySelector('nav');
        const userEl = document.createElement('div');
        userEl.className = 'flex items-center gap-2 ml-2';
        userEl.innerHTML = `
          <img src="${data.user.picture || ''}" alt="" class="w-7 h-7 rounded-full border-2 border-emerald-400 ${data.user.picture ? '' : 'hidden'}">
          <button onclick="fetch('/auth/logout',{method:'POST'}).then(()=>location.href='/')" class="text-xs font-medium text-gray-500 hover:text-red-600 transition-colors hidden sm:inline-block">Sign out</button>
        `;
        nav.appendChild(userEl);
      } else {
        // Not logged in — show CTA
        if (cta) cta.style.display = '';
      }
    }).catch(() => {});
  }

  // --- FOOTER ---
  function injectFooter() {
    if (skipFooter) return;
    // Don't inject if page already has a <footer data-shared> tag
    if (document.querySelector('footer[data-shared]')) return;

    const footer = document.createElement('footer');
    footer.setAttribute('data-shared', 'true');
    footer.className = 'border-t border-gray-200 bg-gray-50 py-8 mt-auto';
    footer.innerHTML = `
      <div class="max-w-5xl mx-auto px-6">
        <div class="flex flex-col sm:flex-row justify-between items-center gap-4">
          <div class="text-sm text-gray-500">
            <span class="font-semibold text-gray-700">Arth</span> · Made in India 🇮🇳
          </div>
          <div class="flex flex-wrap justify-center gap-4 sm:gap-6 text-sm text-gray-500">
            <a href="/about" class="hover:text-gray-900 transition-colors">About</a>
            <a href="/blogs" class="hover:text-gray-900 transition-colors">Blog</a>
            <a href="/careers" class="hover:text-gray-900 transition-colors">Careers</a>
            <a href="/privacy" class="hover:text-gray-900 transition-colors">Privacy</a>
            <a href="/terms" class="hover:text-gray-900 transition-colors">Terms</a>
            <a href="/disclaimer" class="hover:text-gray-900 transition-colors">Disclaimer</a>
            <a href="https://github.com/Suraj1074/finagent" target="_blank" class="hover:text-gray-900 transition-colors">GitHub</a>
          </div>
        </div>
        <p class="text-center text-xs text-gray-400 mt-4">Arth is not a registered financial advisor. All insights are for informational purposes only.</p>
      </div>
    `;

    document.body.appendChild(footer);
  }

  // Run after DOM is ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => { injectHeader(); injectFooter(); });
  } else {
    injectHeader();
    injectFooter();
  }
})();
