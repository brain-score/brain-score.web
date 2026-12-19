// Sidebar toggle functionality
// After a toggle the content area changes width with a CSS transition. Charts that only
// follow a window resize (Plotly responsive) then keep their old width, so send one window
// resize event when the transition is over (transitionend on the area, or a fallback timer
// when the width does not change, for example on a narrow window).
function resizeAfterTransition(element, win, fallbackMs) {
    var done = false;
    var timer = null;
    function finish() {
        if (done) return;
        done = true;
        if (element) element.removeEventListener('transitionend', onEnd);
        win.clearTimeout(timer);
        win.dispatchEvent(new win.Event('resize'));
    }
    function onEnd(event) {
        if (event.target === element) finish();
    }
    if (element) element.addEventListener('transitionend', onEnd);
    timer = win.setTimeout(finish, fallbackMs === undefined ? 500 : fallbackMs);
}
if (typeof module === 'object' && module.exports) module.exports = {resizeAfterTransition: resizeAfterTransition};

if (typeof document !== 'undefined') document.addEventListener('DOMContentLoaded', function() {
    const sidebarToggle = document.getElementById('sidebarToggle');
    const sidebar = document.querySelector('.left-sidebar');
    const contentContainer = document.querySelector('.content-container, .frame-area');
    
    // Check for saved state in localStorage
    const isCollapsed = localStorage.getItem('sidebarCollapsed') === 'true';
    
    // Apply saved state. On a narrow screen the menu is a drawer (mobile-nav.js) and has
    // no collapsed state.
    const narrow = window.matchMedia && window.matchMedia('(max-width: 768px)').matches;
    if (isCollapsed && !narrow) {
        sidebar.classList.add('collapsed');
        if (contentContainer) {
            contentContainer.classList.add('sidebar-collapsed');
        }
    }
    
    // Toggle functionality
    if (sidebarToggle) {
        sidebarToggle.addEventListener('click', function() {
            const isCurrentlyCollapsed = sidebar.classList.contains('collapsed');
            
            if (isCurrentlyCollapsed) {
                // Expand sidebar
                sidebar.classList.remove('collapsed');
                if (contentContainer) {
                    contentContainer.classList.remove('sidebar-collapsed');
                }
                localStorage.setItem('sidebarCollapsed', 'false');
            } else {
                // Collapse sidebar
                sidebar.classList.add('collapsed');
                if (contentContainer) {
                    contentContainer.classList.add('sidebar-collapsed');
                }
                localStorage.setItem('sidebarCollapsed', 'true');
            }
            resizeAfterTransition(contentContainer, window);
        });
    }
}); 