// Arth — Custom GA4 Event Tracking
// GA is loaded by common-ui.js (G-5WV0Y1KEZZ). This file adds custom events.

function trackEvent(name, params) {
  if (window.gtag) gtag('event', name, params || {});
}

// --- CTA Click Tracking (auto-wired) ---
document.addEventListener('click', function(e) {
  var el = e.target.closest('a, button');
  if (!el) return;

  var text = (el.textContent || '').trim();
  var href = el.getAttribute('href') || '';

  // "Try Arth" / "Get Started" / "Start" CTAs
  if (href === '/app' || /try arth|get started|start free/i.test(text)) {
    trackEvent('cta_click', { button_text: text.slice(0, 40), destination: href || 'app' });
  }

  // Sign In click
  if (el.closest('#signin-btn') || el.closest('.g_id_signin') || el.closest('#signinOverlay')) {
    trackEvent('sign_in_click', { method: 'google' });
  }

  // Blog article click
  if (href && href.startsWith('/blogs/')) {
    trackEvent('blog_click', { article_url: href });
  }
});
