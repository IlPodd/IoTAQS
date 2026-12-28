// Keeps #live up to date by loading the same page again and replacing that part.
// The server draws the page once, in one place: there is no second copy of the
// layout here.
const REFRESH_INTERVAL = 10000;

async function refreshLive() {
    const response = await fetch(location.href);
    if (response.redirected) {  // the session has expired
        location.href = response.url;
        return;
    }
    if (!response.ok) return;  // keep the last values and try again later
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    if (document.querySelector('[data-state="moving"]')) return;  // a command started meanwhile
    const updated = page.getElementById('live');
    const current = document.getElementById('live');
    if (!updated || updated.innerHTML === current.innerHTML) return;

    // Keep the keyboard focus on the same control
    const controls = root => [...root.querySelectorAll('a, button, select')];
    const position = controls(current).indexOf(document.activeElement);
    current.replaceWith(updated);
    if (position >= 0) controls(updated)[position]?.focus({ preventScroll: true });
    document.dispatchEvent(new Event('live-updated'));
}

setInterval(() => {
    // Not while a list is open or a barrier is moving
    const busy = document.activeElement?.tagName === 'SELECT' || document.querySelector('[data-state="moving"]');
    if (!busy && !document.hidden) refreshLive().catch(error => console.error('Refresh failed:', error));
}, REFRESH_INTERVAL);
